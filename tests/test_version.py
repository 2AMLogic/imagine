"""Check that package metadata and the CLI derive their version from VERSION.

uv sync rebuilds the editable install when the version file changes. The
agreement test also catches stale metadata when tests run without syncing.
"""

import re
import tomllib
from pathlib import Path

from imagine import __version__

ROOT = Path(__file__).resolve().parent.parent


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
