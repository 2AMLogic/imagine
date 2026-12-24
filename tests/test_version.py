"""Check that package metadata and the CLI derive their version from VERSION.

uv sync rebuilds the editable install when the version file changes. The
agreement test also catches stale metadata when tests run without syncing.
The changelog test keeps the newest release heading in CHANGELOG.md equal to
VERSION, so a bump cannot land without its release notes.
"""

import json
import re
import tomllib
from pathlib import Path

import pytest

from imagine import __version__, cli

ROOT = Path(__file__).resolve().parent.parent

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8


def test_pyproject_does_not_hardcode_version():
    pp = (ROOT / "pyproject.toml").read_text()
    assert not re.search(r'(?m)^\s*version\s*=\s*["\']', pp), (
        "pyproject.toml still has a static version literal; "
        "use dynamic = [\"version\"] with the hatchling VERSION source"
    )


def test_package_init_does_not_hardcode_version():
    src = (ROOT / "imagine" / "__init__.py").read_text()
    assert not re.search(r'__version__\s*=\s*["\']\d+\.\d+', src), (
        "__init__.py still has a hard-coded version literal; "
        "derive it from importlib.metadata / VERSION instead"
    )


def test_uv_tracks_hatch_version_file():
    tools = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]
    cache_keys = tools.get("uv", {}).get("cache-keys", [])
    assert {"file": tools["hatch"]["version"]["path"]} in cache_keys


def test_version_matches_single_source_of_truth():
    assert __version__ == (ROOT / "VERSION").read_text().strip()


def test_changelog_newest_release_heading_matches_version():
    version = (ROOT / "VERSION").read_text().strip()
    headings = re.findall(r"(?m)^## (\d\S*)", (ROOT / "CHANGELOG.md").read_text())
    assert headings, "CHANGELOG.md has no numbered release heading"
    assert headings[0] == version, (
        f"VERSION says {version!r} but the newest release heading in "
        f"CHANGELOG.md is {headings[0]!r}; add the heading and move the "
        "Unreleased entries under it"
    )


def test_cli_version_flag_reports_version(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"imagine {__version__}"


def test_sidecar_tool_reports_version(monkeypatch, tmp_path):
    monkeypatch.setattr(cli.config, "gemini_key", lambda: "fake")
    monkeypatch.setattr(cli.gemini, "generate", lambda *a, **k: [PNG])
    assert cli.main(["gen", "--out", str(tmp_path / "out.png"), "a tiny red dot"]) == 0
    meta = json.loads((tmp_path / "out.png.json").read_text())
    assert meta["tool"] == f"imagine {__version__}"
