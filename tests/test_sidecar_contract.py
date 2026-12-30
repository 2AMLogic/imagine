"""README `## Output contract` is the sidecar schema; these tests pin it to the CLI.

Every documented key list is parsed from `README.md` and never restated here,
so a key the CLI writes that the README lacks, or the reverse, fails. Provider
and `fit_image` doubles keep every run offline: no network, no `magick`.
"""

import json
import re
from pathlib import Path

import pytest

from imagine import cli

README = Path(__file__).resolve().parent.parent / "README.md"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8

GEN_EDIT_SIDECAR = "`gen` / `edit` sidecar"
GEN_EDIT_JSON = "`gen` / `edit` `--json` records"
FIT_SIDECAR = "`fit` sidecar"
SOURCE_RECORD = "`fit` `source_record`"
PINNED = (GEN_EDIT_SIDECAR, GEN_EDIT_JSON, FIT_SIDECAR, SOURCE_RECORD)


def _contract_tables():
    """`{sub-heading: keys}` for every table under the README's `## Output contract`."""
    readme = README.read_text()
    contract = re.compile(r"^## Output contract\n(.*?)(?=^## |\Z)", re.DOTALL | re.MULTILINE)
    section = contract.search(readme)
    assert section, "README.md has no `## Output contract` section"
    tables = {}
    heading = None
    for line in section.group(1).splitlines():
        if line.startswith("### "):
            heading = line[4:].strip()
            tables[heading] = []
        elif line.startswith("|") and heading is not None:
            cell = line.split("|")[1].strip()
            if cell == "Key" or set(cell) <= {"-", ":"}:
                continue
            keys = re.findall(r"`([^`]+)`", cell)
            assert len(keys) == 1, f"{heading}: first column {cell!r} must name exactly one key"
            tables[heading].append(keys[0])
    return tables


def _documented(prefix):
    """The documented key list of the one Output contract table under `prefix`."""
    found = [keys for heading, keys in _contract_tables().items() if heading.startswith(prefix)]
    assert len(found) == 1, f"README.md needs exactly one Output contract table under {prefix!r}"
    keys = found[0]
    assert keys and len(keys) == len(set(keys)), (
        f"Output contract table under {prefix!r} is empty or repeats a key"
    )
    return keys


@pytest.fixture
def offline_gemini(monkeypatch):
    """Gemini credentials resolve and `generate` returns PNG bytes; nothing reaches the network."""
    monkeypatch.setattr(cli.config, "gemini_key", lambda: "fake")
    monkeypatch.setattr(cli.gemini, "generate", lambda *a, **k: [PNG])


def _generation_argv(command, tmp_path, *options):
    out = tmp_path / "out.png"
    if command == "edit":
        source = tmp_path / "in.png"
        source.write_bytes(PNG)
        return ["edit", str(source), "make it blue", "--out", str(out), *options]
    return ["gen", "tiny red dot", "--out", str(out), *options]


def test_every_output_contract_table_is_pinned():
    headings = list(_contract_tables())
    for prefix in PINNED:
        assert sum(heading.startswith(prefix) for heading in headings) == 1, prefix
    assert all(any(heading.startswith(prefix) for prefix in PINNED) for heading in headings)


@pytest.mark.parametrize("command", ["gen", "edit"])
def test_gen_edit_sidecar_keys_match_readme(offline_gemini, tmp_path, command):
    assert cli.main(_generation_argv(command, tmp_path)) == 0
    sidecar = json.loads((tmp_path / "out.png.json").read_text())
    assert set(sidecar) == set(_documented(GEN_EDIT_SIDECAR))


@pytest.mark.parametrize("command", ["gen", "edit"])
def test_gen_edit_json_record_keys_match_readme(offline_gemini, tmp_path, capsys, command):
    assert cli.main(_generation_argv(command, tmp_path, "--json")) == 0
    records = json.loads(capsys.readouterr().out)
    assert len(records) == 1
    documented = set(_documented(GEN_EDIT_SIDECAR)) | set(_documented(GEN_EDIT_JSON))
    assert set(records[0]) == documented


@pytest.mark.parametrize("dest_name", ["owl-fit.png", "owl.png"], ids=["separate", "in-place"])
def test_fit_sidecar_keys_match_readme_with_source_sidecar(
        fit_calls, offline_gemini, tmp_path, dest_name):
    src = tmp_path / "owl.png"
    dest = tmp_path / dest_name
    assert cli.main(["gen", "tiny red dot", "--out", str(src)]) == 0
    assert cli.main(["fit", str(src), "--out", str(dest), "--size", "320x132",
                     "--max-kb", "30", "--mode", "cover"]) == 0
    sidecar = json.loads((tmp_path / f"{dest_name}.json").read_text())
    assert set(sidecar) == set(_documented(FIT_SIDECAR))
    assert set(sidecar["source_record"]) == set(_documented(SOURCE_RECORD))


def test_fit_sidecar_keys_match_readme_without_source_sidecar(fit_calls, tmp_path):
    (tmp_path / "owl.png").write_bytes(PNG)
    assert cli.main(["fit", str(tmp_path / "owl.png")]) == 0
    sidecar = json.loads((tmp_path / "owl-fit.png.json").read_text())
    assert set(sidecar) == set(_documented(FIT_SIDECAR))
    assert sidecar["source_record"] is None
