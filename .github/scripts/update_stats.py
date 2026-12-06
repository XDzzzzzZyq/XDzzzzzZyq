"""Count selected public repositories and replace only the README stats block."""

import argparse
from datetime import datetime, timezone
from fnmatch import fnmatch
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[2]
START = "<!-- PROJECT-STATS:START -->"
END = "<!-- PROJECT-STATS:END -->"


def run(args, *, cwd=None, input=None):
    result = subprocess.run(
        args, cwd=cwd, input=input, text=True, encoding="utf-8",
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
    )
    if result.returncode:
        raise RuntimeError(f"Command failed: {args[0]}\n{result.stderr}\n{result.stdout}")
    return result.stdout.strip()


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
    entries = run(git + ["ls-tree", "-rlz", "HEAD"]).split("\0")
    files = []
    for entry in filter(None, entries):
        metadata, path = entry.split("\t", 1)
        mode, kind, _, size = metadata.split()
        # Exclude submodules and symlinks, even with a source-like extension.
        if (kind == "blob" and mode in {"100644", "100755"} and int(size) > 0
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


def render_stats(results, date):
    lines = [
        f"**{sum(row['code'] for row in results):,} lines of code** across "
        f"**{len(results)} selected repositories**.", "",
        "| Repository | Code lines | Source files | Snapshot |",
        "| :--- | ---: | ---: | :--- |",
    ]
    for row in results:
        url = f"https://github.com/{row['repo']}"
        lines.append(f"| [{row['name']}]({url}) | {row['code']:,} | {row['files']:,} | "
                     f"[`{row['commit'][:7]}`]({url}/tree/{row['commit']}) |")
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
    with tempfile.TemporaryDirectory(prefix="profile-stats-", ignore_cleanup_errors=True) as directory:
        results = [count_repository(repo, config, Path(directory), args.cloc)
                   for repo in config["repositories"]]
    # Write only after every repository has been counted successfully.
    block = render_stats(results, datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    latest = readme_path.read_bytes().decode("utf-8")
    readme_path.write_bytes(replace_stats(latest, block).encode("utf-8"))


if __name__ == "__main__":
    main()
