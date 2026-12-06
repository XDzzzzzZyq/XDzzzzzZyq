# Profile statistics

The [project-stats workflow](workflows/project-stats.yml) counts the public default branches of the repositories in [stats-repos.json](stats-repos.json). It runs daily at approximately **06:23 Asia/Shanghai**, on relevant pushes to `main`, or manually from **Actions → Update project stats → Run workflow**. GitHub may delay scheduled runs.

Push the README and `.github` files to `main` to activate it. The workflow uses the built-in `GITHUB_TOKEN` with `contents: write`; no personal access token or third-party stats account is required. Repository/organization policies must allow Actions to push to `main`. Protected branches that require pull requests will need an allowed bot workflow or a PR-based update instead.

## Counting rules

- Counts code lines with **cloc 2.08**, separately from comments and blanks.
- Includes configured source extensions, shaders, tests, notebook code cells, and build scripts. Notebook outputs and prose are not source code.
- Uses only tracked regular files; ignores submodules, symlinks, empty files, and configured dependency/build/documentation paths. Copies at different paths count separately.
- Neurus excludes `lib`; OpenGL excludes `dep` and `test/gtest`. Review `exclude_paths` when adding a repository or vendored code.
- Counts repository contents, including upstream and collaborator code. It does **not** estimate personal authorship or deduplicate code shared across repositories.
- Links each count to the exact commit counted. Only selected source files are checked out; no target repository code is executed.

To change the selection, edit `repositories` in `stats-repos.json`. Each entry has a display `name`, a public `owner/repo`, and repository-relative `exclude_paths`. Extension and directory rules apply to every repository.

## Local run

With Python 3.10+, Git, Perl, and cloc 2.08 installed:

```sh
python -m unittest discover -s .github/scripts -p 'test_*.py'
python .github/scripts/update_stats.py
# Or supply an explicit Perl script:
python .github/scripts/update_stats.py --cloc perl /path/to/cloc
```

The updater writes only between `PROJECT-STATS` markers in `README.md`, after **all selected repositories** have been counted successfully. An unavailable repository, failed counter, missing marker, or uncounted selected file fails the run without replacing the previous snapshot. The workflow badge links to logs for diagnosis.

GitHub can disable scheduled workflows in public repositories after 60 days without repository activity. If updates stop, check the Actions page and re-enable the workflow. The last successful date remains visible in the README.
