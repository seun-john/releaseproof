"""Regression tests for the December 2026 review (one block per reported bug)."""

from __future__ import annotations

import json
import struct
import zipfile
from pathlib import Path
from typing import Any

import pytest

from releaseproof.cli import main
from releaseproof.core import InputError
from releaseproof.release import releaseproof


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    root.mkdir()
    (root / "app.py").write_text("print('hello')\n", encoding="utf-8")
    return root


def put(root: Path, name: str, text: str | bytes) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(text, bytes):
        path.write_bytes(text)
    else:
        path.write_text(text, encoding="utf-8")
    return path


def build(project: Path, tmp_path: Path, spec: dict[str, Any] | None = None) -> dict[str, Any]:
    return releaseproof(spec or {}, project, "build", tmp_path / "rel.zip")


def names(archive: Path) -> set[str]:
    with zipfile.ZipFile(archive) as bundle:
        return set(bundle.namelist())


def verdict(result: dict[str, Any], name: str) -> dict[str, Any]:
    return next(f for f in result["findings"] if f["evidence"].get("check") == name)


def check(project: Path, tmp_path: Path, spec: dict[str, Any]) -> dict[str, Any]:
    return verdict(build(project, tmp_path, {"checks": [spec]}), spec["check"])


def zip_root(tmp_path: Path, members: dict[str, bytes]) -> Path:
    root = tmp_path / "zipped"
    root.mkdir()
    with zipfile.ZipFile(root / "x.zip", "w") as bundle:
        for name, content in members.items():
            bundle.writestr(name, content)
    return root


# Bug 1: secrets and databases at any depth went into the ZIP.

SECRET_FILES = [
    "config/.env",
    "config/.env.production",
    "prisma/dev.db",
    "prisma/dev.db-journal",
    "data.sqlite",
    "nested/data.sqlite3",
    "key.pem",
    "certs/server.key",
    "deploy/id_rsa",
    "credentials.json",
    "google/client_secret_123.json",
    ".npmrc",
    "sub/.pypirc",
]


def test_build_leaves_out_secret_and_database_files_at_any_depth(
    project: Path, tmp_path: Path
) -> None:
    for name in SECRET_FILES:
        put(project, name, "x")
    put(project, ".next/cache/big", "x")
    put(project, "coverage/lcov.info", "x")
    put(project, "config/.env.example", "API_KEY=\n")
    put(project, "deploy/id_rsa.pub", "ssh-rsa AAAA")
    result = build(project, tmp_path)
    assert names(tmp_path / "rel.zip") == {"app.py", "config/.env.example", "deploy/id_rsa.pub"}
    assert result["findings"][0]["status"] == "BUILT"
    assert "FAIL" not in [f["status"] for f in result["findings"]]


@pytest.mark.parametrize("name", SECRET_FILES)
def test_inspect_fails_when_the_archive_holds_a_secret_file(tmp_path: Path, name: str) -> None:
    root = zip_root(tmp_path, {"app.py": b"print(1)", name: b"x"})
    result = releaseproof({"artifact_path": "x.zip"}, root, "inspect")
    found = verdict(result, "no_secret_files")
    assert found["status"] == "FAIL"
    assert found["evidence"]["problems"] == [name]
    assert result["release_ready"] is False


def test_secret_files_outside_the_package_subdir_are_found(tmp_path: Path) -> None:
    root = zip_root(tmp_path, {"pkg/app.py": b"x", "config/.env": b"KEY=1"})
    result = releaseproof({"artifact_path": "x.zip", "package_subdir": "pkg"}, root, "inspect")
    assert verdict(result, "no_secret_files")["evidence"]["problems"] == ["config/.env"]


def test_secret_file_found_makes_strict_fail(tmp_path: Path) -> None:
    root = zip_root(tmp_path, {"app.py": b"x", "prisma/dev.db": b"x"})
    spec = root / "spec.json"
    spec.write_text(json.dumps({"artifact_path": "x.zip"}), encoding="utf-8")
    assert main(["inspect", str(spec), "--root", str(root), "--strict"]) == 1


def test_allowed_files_may_ship_and_do_not_fail(project: Path, tmp_path: Path) -> None:
    put(project, "tests/fixtures/sample.db", "x")
    result = build(project, tmp_path, {"allow_files": ["tests/fixtures/*.db"]})
    assert "tests/fixtures/sample.db" in names(tmp_path / "rel.zip")
    assert "FAIL" not in [f["status"] for f in result["findings"]]


def test_allow_files_must_be_strings(project: Path, tmp_path: Path) -> None:
    with pytest.raises(InputError, match="allow_files"):
        build(project, tmp_path, {"allow_files": [1]})


def test_build_runs_the_credential_check(project: Path, tmp_path: Path) -> None:
    put(project, "settings.py", 'db_password = "Hunter2026!x"\n')
    result = build(project, tmp_path)
    assert verdict(result, "no_hardcoded_credentials")["status"] == "FAIL"
    assert result["release_ready"] is False


def test_build_credential_check_is_quiet_when_clean(project: Path, tmp_path: Path) -> None:
    result = build(project, tmp_path)
    assert [f["status"] for f in result["findings"]] == [
        "BUILT",
        "NO_EXPECTATIONS",
        "NO_SMOKE_TESTS",
    ]


# Zip-slip and symlinks.


def test_build_does_not_follow_symlinks_out_of_the_project(project: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("private", encoding="utf-8")
    try:
        (project / "linked.txt").symlink_to(outside / "secret.txt")
        (project / "linked_dir").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks not available")
    build(project, tmp_path)
    assert names(tmp_path / "rel.zip") == {"app.py"}


def test_artifact_symlink_out_of_the_root_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    other = zip_root(tmp_path, {"app.py": b"x"})
    try:
        (root / "x.zip").symlink_to(other / "x.zip")
    except OSError:
        pytest.skip("symlinks not available")
    with pytest.raises(InputError, match="escapes"):
        releaseproof({"artifact_path": "x.zip"}, root, "inspect")


@pytest.mark.parametrize("name", ["..\\evil.py", "a/./../../b.py", "//server/share.py"])
def test_more_unsafe_member_paths_are_refused(tmp_path: Path, name: str) -> None:
    root = tmp_path / "r"
    root.mkdir()
    with zipfile.ZipFile(root / "x.zip", "w") as bundle:
        bundle.writestr(zipfile.ZipInfo(name), b"x")
    with pytest.raises((InputError, zipfile.BadZipFile)):
        releaseproof({"artifact_path": "x.zip"}, root, "inspect")


def _lie_about_size(archive: Path, size: int) -> None:
    """Rewrite the declared uncompressed size in the central directory and local header."""
    data = bytearray(archive.read_bytes())
    central = data.rfind(b"PK\x01\x02")
    struct.pack_into("<I", data, central + 24, size)
    struct.pack_into("<I", data, 22, size)
    archive.write_bytes(bytes(data))


def test_a_member_larger_than_declared_is_not_unpacked_in_full(tmp_path: Path) -> None:
    root = tmp_path / "r"
    root.mkdir()
    with zipfile.ZipFile(root / "x.zip", "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("big.bin", b"\0" * 5_000_000)
    _lie_about_size(root / "x.zip", 10)
    with pytest.raises((InputError, zipfile.BadZipFile)):
        releaseproof({"artifact_path": "x.zip"}, root, "inspect")


def test_report_may_not_overwrite_the_artifact(tmp_path: Path) -> None:
    root = zip_root(tmp_path, {"app.py": b"x"})
    before = (root / "x.zip").read_bytes()
    spec = root / "spec.json"
    spec.write_text(json.dumps({"artifact_path": "x.zip"}), encoding="utf-8")
    for flag in ("-o", "--html"):
        code = main(["inspect", str(spec), "--root", str(root), flag, str(root / "x.zip")])
        assert code == 2
    assert (root / "x.zip").read_bytes() == before


# Bug 2: the credential check flagged code that reads the environment and missed real values.


@pytest.mark.parametrize(
    "text",
    [
        'password = os.environ.get("DB_PASSWORD")\n',
        "api_key = settings.API_KEY\n",
        'token = request.headers.get("X-Token")\n',
        "const secret = process.env.APP_SECRET;\n",
        "password: string;\n",
        "def login(password=None):\n",
    ],
)
def test_code_that_reads_a_secret_is_not_a_credential(
    project: Path, tmp_path: Path, text: str
) -> None:
    name = "src/app.ts" if "const" in text or "string;" in text else "settings.py"
    put(project, name, text)
    assert check(project, tmp_path, {"check": "no_hardcoded_credentials"})["status"] == "PASS"


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("settings.py", 'db_password = "Latest2026!"\n'),
        ("settings.py", "DB_PASSWORD = 'Contest99#'\n"),
        ("src/config.js", 'module.exports = { apiKey: "q8Zr2Lm0Pw7Xs4Tv" };\n'),
        ("config/app.ini", "db_password = Latest2026!\n"),
    ],
)
def test_real_values_with_placeholder_letters_are_credentials(
    project: Path, tmp_path: Path, name: str, text: str
) -> None:
    put(project, name, text)
    assert check(project, tmp_path, {"check": "no_hardcoded_credentials"})["status"] == "FAIL"


@pytest.mark.parametrize(
    "text",
    [
        'password = "your_password_here"\n',
        'api_key = "test-key-0000"\n',
        'token = "xxxxxxxxxxxx"\n',
        'secret = "change-me-please1"\n',
    ],
)
def test_whole_word_placeholders_still_pass(project: Path, tmp_path: Path, text: str) -> None:
    put(project, "settings.py", text)
    assert check(project, tmp_path, {"check": "no_hardcoded_credentials"})["status"] == "PASS"


# Bug 3: JSON with comments (tsconfig.json and friends) failed json_valid.


@pytest.mark.parametrize(
    "name", ["tsconfig.json", "tsconfig.build.json", ".vscode/settings.json", "jsconfig.json"]
)
def test_jsonc_files_may_have_comments_and_trailing_commas(
    project: Path, tmp_path: Path, name: str
) -> None:
    text = (
        '{\n  // compiler options\n  "compilerOptions": {"strict": true, /* yes */},\n'
        '  "include": ["src/**/*", "http://x//y"],\n}\n'
    )
    put(project, name, text)
    assert check(project, tmp_path, {"check": "json_valid"})["status"] == "PASS"


def test_ordinary_json_still_may_not_have_comments(project: Path, tmp_path: Path) -> None:
    put(project, "data.json", '{"a": 1 // no\n}')
    assert check(project, tmp_path, {"check": "json_valid"})["status"] == "FAIL"


def test_broken_jsonc_still_fails(project: Path, tmp_path: Path) -> None:
    put(project, "tsconfig.json", '{"a": /* never closed }')
    assert check(project, tmp_path, {"check": "json_valid"})["status"] == "FAIL"


# Bug 4 and 5: odd resources aborted the run or were misreported.


def datapackage(project: Path, *resources: dict[str, Any]) -> None:
    put(project, "datapackage.json", json.dumps({"resources": list(resources)}))


def test_non_utf8_csv_is_a_problem_not_a_crash(project: Path, tmp_path: Path) -> None:
    put(project, "latin.csv", "name\nJos\xe9\n".encode("latin-1"))
    put(project, "ok.csv", "a\n1\n")
    datapackage(project, {"path": "latin.csv", "rows": 1}, {"path": "ok.csv", "rows": 1})
    found = check(project, tmp_path, {"check": "row_counts_match"})
    assert found["status"] == "FAIL"
    assert found["evidence"]["problems"] == ["latin.csv: is not valid utf-8 text"]


def test_declared_encoding_is_used(project: Path, tmp_path: Path) -> None:
    put(project, "latin.csv", "name\nJos\xe9\n".encode("latin-1"))
    datapackage(project, {"path": "latin.csv", "rows": 1, "encoding": "latin-1"})
    assert check(project, tmp_path, {"check": "row_counts_match"})["status"] == "PASS"


def test_list_path_and_string_rows_are_skipped_with_a_reason(
    project: Path, tmp_path: Path
) -> None:
    put(project, "ok.csv", "a\n1\n")
    datapackage(
        project,
        {"path": ["ok.csv"], "rows": 1},
        {"path": "ok.csv", "rows": "1"},
        {"path": "ok.csv", "rows": 1},
    )
    found = check(project, tmp_path, {"check": "row_counts_match"})
    assert found["status"] == "PASS"
    assert found["evidence"]["skipped"] == [
        "['ok.csv']: path is not a single file path",
        "ok.csv: rows is not a whole number",
    ]


def test_only_unusable_resources_is_unchecked(project: Path, tmp_path: Path) -> None:
    put(project, "ok.csv", "a\n1\n")
    datapackage(project, {"path": "ok.csv", "rows": "1"})
    assert check(project, tmp_path, {"check": "row_counts_match"})["status"] == "UNCHECKED"


def test_resource_path_escaping_the_release_is_a_problem(project: Path, tmp_path: Path) -> None:
    put(project, "ok.csv", "a\n1\n")
    datapackage(project, {"path": "../../x.csv", "rows": 1}, {"path": "ok.csv", "rows": 1})
    found = check(project, tmp_path, {"check": "row_counts_match"})
    assert found["status"] == "FAIL"
    assert found["evidence"]["problems"] == ["../../x.csv: path escapes the release"]


# Bug 6: "## Version 1.2.0" headings were skipped.


@pytest.mark.parametrize(
    "heading", ["## Version 1.2.0 (2026-11-01)", "## Release v1.2.0", "## [1.2.0] - 2026-11-01"]
)
def test_changelog_heading_with_a_word_before_the_number(
    project: Path, tmp_path: Path, heading: str
) -> None:
    put(project, "pyproject.toml", '[project]\nversion = "1.2.0"\n')
    put(project, "CHANGELOG.md", f"# Changelog\n\n## Unreleased\n\n{heading}\n\n## 1.1.0\n")
    assert check(project, tmp_path, {"check": "version_matches_changelog"})["status"] == "PASS"


# Docs gap: expected_stdout was compared with the redacted output.


def test_expected_stdout_is_matched_before_redaction(project: Path, tmp_path: Path) -> None:
    spec = {
        "commands": [["{python}", "-c", "print('contact ' + 'ada' + '@example.com')"]],
        "expected_stdout": {"0": "ada@example.com"},
    }
    result = releaseproof(spec, project, "build", tmp_path / "rel.zip", allow_execution=True)
    statuses = [f["status"] for f in result["findings"]]
    assert statuses[-1] == "PASS", statuses
    assert "ada@example.com" not in json.dumps(result["runs"])

