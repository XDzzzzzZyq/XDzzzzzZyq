import json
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
        rows = [{"name": "A", "repo": "owner/a", "code": 1000, "files": 2, "commit": "a" * 40},
                {"name": "B", "repo": "owner/b", "code": 50, "files": 1, "commit": "b" * 40}]
        block = render_stats(rows, "2026-12-06")
        self.assertIn("**1,050 lines of code**", block)
        self.assertIn("**2 selected repositories**", block)
        self.assertIn("https://github.com/owner/a/tree/" + "a" * 40, block)
        self.assertIn("2026-12-06 UTC", block)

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
                  patch.object(update_stats, "count_repository", side_effect=[{}, RuntimeError("offline")])):
                with self.assertRaisesRegex(RuntimeError, "offline"):
                    update_stats.main()
            self.assertEqual(readme.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
