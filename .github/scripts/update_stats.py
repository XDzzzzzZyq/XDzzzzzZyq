"""Count selected public repositories and replace only the README stats block."""

import argparse
from datetime import datetime, timezone
from fnmatch import fnmatch
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[2]
START = "<!-- PROJECT-STATS:START -->"
END = "<!-- PROJECT-STATS:END -->"
ACTIVITY_QUERY = """
query($owner: String!, $name: String!, $commit: GitObjectID!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    object(oid: $commit) {
      ... on Commit {
        history(first: 100, after: $cursor) {
          nodes { oid additions deletions author { name email user { id } } }
          pageInfo { hasNextPage endCursor }
        }
      }
    }
  }
}
"""


def run(args, *, cwd=None, input=None):
    result = subprocess.run(
        args, cwd=cwd, input=input, text=True, encoding="utf-8",
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
    )
    if result.returncode:
        raise RuntimeError(f"Command failed: {args[0]}\n{result.stderr}\n{result.stdout}")
    return result.stdout.strip()


def github(endpoint):
    return json.loads(run(["gh", "api", endpoint]))


def matches_author(author, user_id, aliases):
    linked_user = author.get("user") or {}
    if linked_user.get("id") == user_id:
        return True
    email = author.get("email", "").strip().casefold()
    if email and hashlib.sha256(email.encode("utf-8")).hexdigest() in aliases.get("email_hashes", []):
        return True
    # Names are not unique: never override attribution to another GitHub account.
    name = " ".join(author.get("name", "").split()).casefold()
    names = {" ".join(value.split()).casefold() for value in aliases.get("unlinked_names", [])}
    return not linked_user and bool(name) and name in names


def personal_activity(repo, commit, author, aliases=None):
    owner, name = repo.split("/")
    activity = {}
    cursor = None
    while True:
        payload = {"query": ACTIVITY_QUERY, "variables": {
            "owner": owner, "name": name, "commit": commit,
            "cursor": cursor,
        }}
        response = json.loads(run(["gh", "api", "graphql", "--input", "-"], input=json.dumps(payload)))
        if response.get("errors"):
            raise RuntimeError(f"GitHub activity query failed: {response['errors']}")
        history = response["data"]["repository"]["object"]["history"]
        for node in history["nodes"]:
            if matches_author(node.get("author") or {}, author, aliases or {}):
                activity[node["oid"]] = {"added": node["additions"], "deleted": node["deletions"]}
        if not history["pageInfo"]["hasNextPage"]:
            return activity
        next_cursor = history["pageInfo"]["endCursor"]
        if not next_cursor or next_cursor == cursor:
            raise ValueError("GitHub returned a non-advancing history cursor")
        cursor = next_cursor


def selected(path, config, repository):
    file = PurePosixPath(path)
    if any(part in config["exclude_dirs"] for part in file.parts[:-1]):
        return False
    if any(path == prefix or path.startswith(prefix + "/")
           for prefix in repository["exclude_paths"]):
        return False
    if any(fnmatch(file.name, pattern) for pattern in config["exclude_globs"]):
        return False
    return (file.suffix.lower() in config["extensions"]
            or file.name in config["filenames"])


def count_repository(repository, config, work, cloc):
    repo = repository["repo"]
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise ValueError(f"Invalid repository: {repo}")
    checkout = work / repo.replace("/", "--")
    # Fetch the default branch, but materialize only selected source files.
    # No submodules, LFS downloads, builds, or repository scripts are run.
    run(["git", "clone", "--quiet", "--depth=1", "--filter=blob:none",
         "--no-checkout", f"https://github.com/{repo}.git", str(checkout)])
    git = ["git", "-c", "core.fsmonitor=false", "-C", str(checkout)]
    commit = run(git + ["rev-parse", "HEAD"])
    # --long asks for blob sizes, which can fetch every blob in a partial clone.
    # Enumerate tree metadata only, then filter before downloading any contents.
    entries = run(git + ["ls-tree", "-rz", "HEAD"]).split("\0")
    files = []
    for entry in filter(None, entries):
        metadata, path = entry.split("\t", 1)
        mode, kind, _ = metadata.split()
        # Exclude submodules and symlinks, even with a source-like extension.
        if (kind == "blob" and mode in {"100644", "100755"}
                and selected(path, config, repository)):
            if "\n" in path or "\r" in path:
                raise ValueError(f"Unsupported newline in file path: {path!r}")
            files.append(path)
    if not files:
        raise ValueError(f"No source files selected for {repo}")
    run(git + ["--literal-pathspecs", "-c", "filter.lfs.smudge=", "-c", "filter.lfs.process=",
               "-c", "filter.lfs.required=false", "restore", "--source=HEAD",
               "--worktree", "--pathspec-from-file=-", "--pathspec-file-nul"],
        input="\0".join(files) + "\0")
    files = [path for path in files if (checkout / path).stat().st_size > 0]
    if not files:
        raise ValueError(f"No nonempty source files selected for {repo}")
    file_list = work / "source-files.txt"
    file_list.write_text("\n".join(files) + "\n", encoding="utf-8")
    report = json.loads(run(cloc + [
        f"--list-file={file_list}", "--json", "--quiet", "--skip-uniqueness",
        "--force-lang=GLSL,glsl", "--timeout=0",
    ], cwd=checkout))
    total = report.get("SUM", {})
    if total.get("nFiles", 0) != len(files):
        raise ValueError(f"{repo}: selected {len(files)} files, but cloc counted "
                         f"{total.get('nFiles', 0)}; inspect unsupported or skipped files")
    print(f"{repo}: {total['code']:,} code lines in {total['nFiles']:,} files", flush=True)
    return {**repository, "commit": commit, "code": total["code"], "files": total["nFiles"]}


def cache_fingerprint(config, counter_version, author):
    # Normalize script line endings so local Windows and CI runs use the same key.
    rules = json.dumps(config, sort_keys=True) + Path(__file__).read_text(encoding="utf-8")
    return hashlib.sha256((rules + counter_version + author).encode("utf-8")).hexdigest()


def collect_stats(config, work, cloc, cache):
    counter_version = run(cloc + ["--version"])
    author = github(f"users/{config['github_user']}")["node_id"]
    fingerprint = cache_fingerprint(config, counter_version, author)
    previous = cache.get("repositories", {}) if cache.get("fingerprint") == fingerprint else {}
    results = []
    for repository in config["repositories"]:
        repo = repository["repo"]
        head = github(f"repos/{repo}/commits/HEAD")["sha"]
        cached = previous.get(repo)
        if cached and cached["commit"] == head:
            print(f"{repo}: unchanged; using cached source and activity counts", flush=True)
            results.append(cached)
            continue
        print(f"{repo}: refreshing source and personal activity", flush=True)
        result = count_repository(repository, config, work, cloc)
        # Use the counted commit even if the branch advanced during the clone.
        result["activity"] = personal_activity(repo, result["commit"], author, config.get("author_aliases", {}))
        print(f"{repo}: {len(result['activity']):,} authored commits", flush=True)
        results.append(result)
    return results, {"fingerprint": fingerprint, "repositories": {row["repo"]: row for row in results}}


def render_stats(results, date):
    # A commit shared by multiple selected repositories contributes only once.
    unique_activity = {}
    for row in results:
        unique_activity.update(row["activity"])
    added = sum(commit["added"] for commit in unique_activity.values())
    deleted = sum(commit["deleted"] for commit in unique_activity.values())
    lines = [
        f"**{sum(row['code'] for row in results):,} lines of code** across "
        f"**{len(results)} selected repositories**.", "",
        f"My activity in these repositories: **{len(unique_activity):,} commits** · "
        f"**+{added:,} lines added** · **−{deleted:,} lines deleted**.", "",
        "| Repository | Code lines | Source files | Snapshot |",
        "| :--- | ---: | ---: | :--- |",
    ]
    for row in results:
        url = f"https://github.com/{row['repo']}"
        lines.append(f"| [{row['name']}]({url}) | {row['code']:,} | {row['files']:,} | "
                     f"[`{row['commit'][:7]}`]({url}/tree/{row['commit']}) |")
    lines += ["", "<details>", "<summary>My contributions by project</summary>", "",
              "| Repository | Authored commits | Lines added | Lines deleted |",
              "| :--- | ---: | ---: | ---: |"]
    for row in results:
        activity = row["activity"]
        lines.append(f"| {row['name']} | {len(activity):,} | "
                     f"+{sum(item['added'] for item in activity.values()):,} | "
                     f"−{sum(item['deleted'] for item in activity.values()):,} |")
    lines += ["", "Shared commits count once in the activity total above; each repository row includes its own history.",
              "", "</details>"]
    lines += ["", f"Updated **{date} UTC** · Refreshed daily by GitHub Actions."]
    return "\n".join(lines)


def replace_stats(readme, block):
    if readme.count(START) != 1 or readme.count(END) != 1:
        raise ValueError("README must contain exactly one pair of project-stats markers")
    before, rest = readme.split(START)
    if END not in rest:
        raise ValueError("Project-stats markers are out of order")
    _, after = rest.split(END)
    return before + START + "\n" + block + "\n" + END + after


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cloc", nargs="+", default=["cloc"], help="Counter command, e.g. perl /path/to/cloc")
    args = parser.parse_args()
    config = json.loads((ROOT / ".github/stats-repos.json").read_text(encoding="utf-8"))
    readme_path = ROOT / "README.md"
    # Preserve the surrounding bytes, including existing line endings.
    readme = readme_path.read_bytes().decode("utf-8")
    replace_stats(readme, "")  # Validate before fetching any repositories.
    cache_path = ROOT / ".github/stats-cache.json"
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
    with tempfile.TemporaryDirectory(prefix="profile-stats-", ignore_cleanup_errors=True) as directory:
        results, refreshed_cache = collect_stats(config, Path(directory), args.cloc, cache)
    # Write only after every repository has been counted successfully.
    block = render_stats(results, datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    latest = readme_path.read_bytes().decode("utf-8")
    readme_path.write_bytes(replace_stats(latest, block).encode("utf-8"))
    cache_path.write_text(json.dumps(refreshed_cache, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
