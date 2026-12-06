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

With Python 3.10+, Git, GitHub CLI (`gh`, authenticated), Perl, and cloc 2.08 installed:

```sh
python -m unittest discover -s .github/scripts -p 'test_*.py'
python .github/scripts/update_stats.py
# Or supply an explicit Perl script:
python .github/scripts/update_stats.py --cloc perl /path/to/cloc
```

The updater writes only between `PROJECT-STATS` markers in `README.md`, after **all selected repositories** have been counted successfully. An unavailable repository, failed counter, missing marker, or uncounted selected file fails the run without replacing the previous snapshot. The workflow badge links to logs for diagnosis.

## Personal activity and caching

`github_user` selects the author account. GitHub's GraphQL API supplies commits and additions/deletions from the history reachable at each counted default-branch commit. The updater matches the linked account, confirmed email aliases, or exact configured names for authors that GitHub has not linked to an account. A name match never overrides attribution to another GitHub account. These are cumulative edits to all text files, including documentation, generated files, and repeated edits—not current source lines or a measure of code ownership.

`author_aliases.email_hashes` contains SHA-256 hashes of trimmed, lowercase email addresses, so the school address is not written verbatim in this public repository. `author_aliases.unlinked_names` contains confirmed names, compared case-insensitively with normalized whitespace. Hashes identify aliases; they are not secret credentials. Add aliases only for identities the author has confirmed. The public PinFuse repository has a short published history; development commits in another repository are not automatically included.

The combined activity total deduplicates commit SHAs shared by multiple selected repositories. Per-repository rows retain their individual histories. Source totals remain the sum of the selected repositories.

`.github/stats-cache.json` stores the source counts and per-commit activity data. Every run checks the public default-branch SHA; unchanged repositories reuse their cached results. Changes to the author, repository selection, counting rules, script, or cloc version invalidate the cache. If GitHub attribution changes without a new commit, remove the cache file and rerun to refresh it. The built-in workflow token is passed to `gh`; no personal token is required for these public repositories.

The API-backed activity and persisted-cache approach was inspired by [FLwolfy's workflow](https://github.com/FLwolfy/FLwolfy/blob/main/.github/workflows/update_profile_assets.yml), implemented here independently with SHA-based validation and shared-commit deduplication. Its cards and visual design are not used.

GitHub can disable scheduled workflows in public repositories after 60 days without repository activity. If updates stop, check the Actions page and re-enable the workflow. The last successful date remains visible in the README.

## Visual cards

After the data refresh, `render_stats.py` generates four standalone SVGs in `assets/stats`: light/dark themes for desktop/mobile. The README's `<picture>` selects the appropriate variant, while an expandable table retains exact values and commit links. The cards use system fonts and embedded SVG shapes, with no scripts, external fonts, or image service.

To update the design using the existing snapshot, run `python .github/scripts/render_stats.py`. This does not make network requests, alter the data cache, or invalidate counts. The date comes from the last stats update. Project cards show current source lines and file counts. They do not show ownership percentages or use commit counts to imply how much code the author wrote; personal activity is kept separate.
