import json
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import update_stats
from update_stats import START, END, render_stats, replace_stats, selected


class StatsTests(unittest.TestCase):
    def test_preserves_everything_outside_markers(self):
        before, after = "intro\r\n", "\r\ncontacts\r\n"
        original = before + START + "\nold\n" + END + after
        updated = replace_stats(original, "new")
        self.assertEqual(updated, before + START + "\nnew\n" + END + after)
        self.assertEqual(replace_stats(updated, "new"), updated)

    def test_rejects_ambiguous_or_reversed_markers(self):
        for value in ["no markers", START + START + END, END + START, START + END + END]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                replace_stats(value, "new")

    def test_dependency_exclusions_respect_directory_boundaries(self):
        config = {"extensions": [".cpp", ".glsl", ".wgsl", ".ipynb"],
                  "filenames": ["CMakeLists.txt"], "exclude_dirs": ["build"],
                  "exclude_globs": ["*.generated.*"]}
        repo = {"exclude_paths": ["dep"]}
        for path in ["src/main.cpp", "res/test.frag.glsl", "splat.vert.wgsl",
                     "demo.ipynb", "CMakeLists.txt", "department/file.cpp"]:
            self.assertTrue(selected(path, config, repo), path)
        for path in ["dep/main.cpp", "src/build/file.cpp", "src/api.generated.cpp", "data.csv"]:
            self.assertFalse(selected(path, config, repo), path)

    def test_totals_and_commit_links(self):
        shared = {"c" * 40: {"added": 12, "deleted": 3}}
        rows = [{"name": "A", "repo": "owner/a", "code": 1000, "files": 2, "commit": "a" * 40, "activity": shared},
                {"name": "B", "repo": "owner/b", "code": 50, "files": 1, "commit": "b" * 40, "activity": shared}]
        block = render_stats(rows, "2026-12-06")
        self.assertIn("**1,050 lines of code**", block)
        self.assertIn("**2 selected repositories**", block)
        self.assertIn("https://github.com/owner/a/tree/" + "a" * 40, block)
        self.assertIn("2026-12-06 UTC", block)
        self.assertIn("**1 commits**", block)
        self.assertIn("**+12 lines added**", block)
        self.assertIn("**−3 lines deleted**", block)

    def test_activity_paginates_at_fixed_commit_and_matches_author(self):
        def page(oid, more, cursor):
            return json.dumps({"data": {"repository": {"object": {"history": {
                "nodes": [{"oid": oid, "additions": 10, "deletions": 2,
                           "author": {"name": "User", "email": "user@example.com", "user": {"id": "author-id"}}},
                          {"oid": "someone-else", "additions": 100, "deletions": 20,
                           "author": {"name": "Someone else", "email": "other@example.com", "user": {"id": "other-id"}}}],
                "pageInfo": {"hasNextPage": more, "endCursor": cursor},
            }}}}})
        with patch.object(update_stats, "run", side_effect=[page("a", True, "next"), page("b", False, None)]) as mocked:
            activity = update_stats.personal_activity("owner/repo", "fixed-sha", "author-id")
        self.assertEqual(set(activity), {"a", "b"})
        variables = [json.loads(call.kwargs["input"])["variables"] for call in mocked.call_args_list]
        self.assertEqual([v["cursor"] for v in variables], [None, "next"])
        self.assertTrue(all(v["commit"] == "fixed-sha" for v in variables))

    def test_aliases_match_exact_identity_without_claiming_other_accounts(self):
        aliases = {"email_hashes": [hashlib.sha256(b"school@example.edu").hexdigest()],
                   "unlinked_names": ["Yuqian Zhang"]}
        matched = [
            {"name": "Different name", "user": {"id": "mine"}},
            {"name": "Alias", "email": " School@Example.edu ", "user": None},
            {"name": "  yuqian   ZHANG ", "email": "unlinked@example.com", "user": None},
        ]
        unmatched = [
            {"name": "Yuqian Zhang", "email": "other@example.com", "user": {"id": "someone-else"}},
            {"name": "Yuqian Zhang Jr.", "user": None},
            {"name": "Unknown", "email": "other@example.com", "user": None},
            {},
        ]
        for author in matched:
            self.assertTrue(update_stats.matches_author(author, "mine", aliases), author)
        for author in unmatched:
            self.assertFalse(update_stats.matches_author(author, "mine", aliases), author)

    def test_cache_reuses_same_sha_but_invalidates_changes(self):
        config = {"github_user": "user", "repositories": [{"repo": "owner/a"}]}
        row = {"repo": "owner/a", "commit": "sha-a", "code": 1, "files": 1}
        with (patch.object(update_stats, "run", return_value="2.08"),
              patch.object(update_stats, "github", side_effect=lambda path: {"node_id": "user-id"} if path.startswith("users/") else {"sha": row["commit"]}),
              patch.object(update_stats, "count_repository", side_effect=lambda *args: dict(row)) as counter,
              patch.object(update_stats, "personal_activity", return_value={}) as activity):
            _, cache = update_stats.collect_stats(config, Path("unused"), ["cloc"], {})
            update_stats.collect_stats(config, Path("unused"), ["cloc"], cache)
            self.assertEqual(counter.call_count, 1)
            self.assertEqual(activity.call_count, 1)
            # Same history length, different SHA must invalidate the cached snapshot.
            row["commit"] = "rewritten-sha"
            _, cache = update_stats.collect_stats(config, Path("unused"), ["cloc"], cache)
            self.assertEqual(counter.call_count, 2)
            config["exclude_dirs"] = ["vendor"]
            update_stats.collect_stats(config, Path("unused"), ["cloc"], cache)
            self.assertEqual(counter.call_count, 3)

    def test_source_selection_does_not_request_blob_sizes(self):
        config = {"extensions": [".py"], "filenames": [], "exclude_dirs": [], "exclude_globs": []}
        repository = {"name": "A", "repo": "owner/a", "exclude_paths": ["vendor"]}
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            def command(args, **kwargs):
                if "ls-tree" in args:
                    self.assertIn("-rz", args)
                    return "100644 blob a\tsrc/code.py\0" + "100644 blob b\tsrc/empty.py\0" + "100644 blob c\tvendor/lib.py\0" + "120000 blob d\tlink.py\0"
                if "restore" in args:
                    self.assertEqual(kwargs["input"], "src/code.py\0src/empty.py\0")
                    source = work / "owner--a/src"
                    source.mkdir(parents=True)
                    (source / "code.py").write_text("print(1)\n")
                    (source / "empty.py").write_text("")
                if args[0] == "cloc":
                    self.assertEqual((work / "source-files.txt").read_text(), "src/code.py\n")
                    return json.dumps({"SUM": {"nFiles": 1, "code": 1}})
                return "sha"
            with patch.object(update_stats, "run", side_effect=command):
                result = update_stats.count_repository(repository, config, work, ["cloc"])
            self.assertEqual(result["files"], 1)

    def test_failed_count_keeps_previous_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".github").mkdir()
            (root / ".github/stats-repos.json").write_text(
                json.dumps({"repositories": [{"repo": "owner/a"}, {"repo": "owner/b"}]}))
            readme = root / "README.md"
            original = ("intro\r\n" + START + "\nprevious snapshot\n" + END).encode()
            readme.write_bytes(original)
            with (patch.object(update_stats, "ROOT", root),
                  patch("sys.argv", ["update_stats.py"]),
                  patch.object(update_stats, "collect_stats", side_effect=RuntimeError("offline"))):
                with self.assertRaisesRegex(RuntimeError, "offline"):
                    update_stats.main()
            self.assertEqual(readme.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
