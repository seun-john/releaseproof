# Changelog

## Unreleased

- Fixed: `build` packed nested `.env` files, `dev.db` and other databases, `*.pem`/`*.key` files, `credentials.json` and `.next/`. Secret and database files are now left out at any depth, and every action fails (`no_secret_files`) when an archive holds one, unless its path is in the new `allow_files` list.
- `build` runs `no_hardcoded_credentials` on what it packed and reports it when something is found.
- Fixed: the credential check flagged `os.environ.get(...)` and similar code and missed `db_password = "Latest2026!"`. Source files now count only quoted values, the keyword may end a longer name, and placeholder words match whole words only.
- Fixed: `json_valid` failed `tsconfig.json` and other JSON-with-comments files.
- Fixed: a non-UTF-8 CSV, a list-valued `path` or a path outside the release in `datapackage.json` aborted the whole run; `rows` given as a string was reported as a mismatch. A declared `encoding` is now used.
- Fixed: changelog headings such as `## Version 1.2.0` were skipped.
- `expected_stdout` is matched before redaction.
- Archives are unpacked in chunks with a running size limit; `-o` and `--html` may not overwrite the archive that `inspect` or `test` checks.

- New `checks` list in the spec: nine content checks on the unpacked release (`json_valid`, `max_file_bytes`, `no_todo_markers`, `no_hardcoded_credentials`, `no_absolute_paths`, `dependencies_pinned`, `license_matches`, `version_matches_changelog`, `row_counts_match`). Each gives `PASS` or `FAIL`, or the new `UNCHECKED` when its inputs are missing or not recognised; `UNCHECKED` keeps `release_ready` false and counts as undecided (`inputs_missing`) in the coverage.
- Existing specs behave as before: without `checks` the report is unchanged.
- The report has a `coverage` block (required files and smoke commands decided or not; reasons `not_executed`, `install_failed`, `timed_out`), a one-line summary on stderr and in the HTML report.
- `--min-coverage PCT`: exit 3 when fewer than PCT percent of items were decided and nothing else failed.

## 0.1.0

First release.

- `build`: create a source ZIP that leaves out secrets, databases, archives and reports.
- `inspect`: validate an archive (path traversal, links, duplicates, encryption, size limits) and check expected files.
- `test`: with `--allow-execution`, run smoke commands from a temporary copy (or a fresh virtual environment for a wheel); timeouts stop the whole process tree.
