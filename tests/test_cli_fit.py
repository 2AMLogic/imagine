import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from imagine import cli, postprocess

# Non-PNG sources are the guard: a .png source produces the same destination
# under either naming rule, so it is kept only for completeness.
DEFAULT_DEST_CASES = [
    ("photo.jpg", "photo-fit.png"),
    ("anim.webp", "anim-fit.png"),
    ("noext", "noext-fit.png"),
    ("archive.tar.gz", "archive.tar-fit.png"),
    ("owl.png", "owl-fit.png"),
]


def _make_source(tmp_path, name):
    src = tmp_path / name
    src.write_bytes(b"\x00" * 4)
    return src


@pytest.mark.parametrize("name,expected", DEFAULT_DEST_CASES)
def test_fit_default_dest_forces_png(fit_calls, tmp_path, name, expected):
    src = _make_source(tmp_path, name)
    assert cli.main(["fit", str(src)]) == 0
    assert fit_calls[0]["dest"] == tmp_path / expected


@pytest.mark.parametrize("out", ["out.jpg", "out.webp", "renamed"])
def test_fit_explicit_out_passed_through(fit_calls, tmp_path, out):
    src = _make_source(tmp_path, "photo.jpg")
    dest = tmp_path / out
    assert cli.main(["fit", str(src), "--out", str(dest)]) == 0
    assert fit_calls[0]["dest"] == dest


def test_fit_stdout_is_dest_path_only(fit_calls, tmp_path, capsys):
    src = _make_source(tmp_path, "photo.jpg")
    cli.main(["fit", str(src)])
    assert capsys.readouterr().out == str(tmp_path / "photo-fit.png") + "\n"


def test_fit_flags_reach_fit_image(fit_calls, tmp_path):
    src = _make_source(tmp_path, "photo.jpg")
    cli.main(["fit", str(src), "--size", "320x132", "--max-kb", "64",
              "--mode", "cover"])
    call = fit_calls[0]
    assert call["src"] == src
    assert call["size"] == "320x132"
    assert call["max_kb"] == 64
    assert call["mode"] == "cover"


def test_fit_parser_defaults(fit_calls, tmp_path):
    src = _make_source(tmp_path, "photo.jpg")
    cli.main(["fit", str(src)])
    call = fit_calls[0]
    assert call["size"] is None
    assert call["max_kb"] is None
    assert call["mode"] == "contain"


def test_fit_missing_source_exits_without_calling_fit(fit_calls, tmp_path):
    missing = tmp_path / "gone.jpg"
    with pytest.raises(SystemExit) as ei:
        cli.main(["fit", str(missing)])
    assert str(ei.value) == f"imagine: no such file: {missing}"
    assert fit_calls == []


FITTED_PNG = b"\x89PNG\r\n\x1a\n" + b"\xff" * 8

INVALID_FIT_OPTIONS = [
    ("out.png", "--size", "invalid",
     "imagine: --size must be WxH pixels, e.g. 320x132, got 'invalid'\n"),
    ("out.png", "--size", "16:9",
     "imagine: --size must be WxH pixels, e.g. 320x132, got '16:9'\n"),
    ("out.png", "--size", "0x512",
     "imagine: --size dimensions must be >= 1, got '0x512'\n"),
    ("out.png", "--size", "512x0",
     "imagine: --size dimensions must be >= 1, got '512x0'\n"),
    ("out.png", "--size", "0x0",
     "imagine: --size dimensions must be >= 1, got '0x0'\n"),
    ("out.png", "--max-kb", "0", "imagine: --max-kb must be >= 1, got 0\n"),
    ("out.jpg", "--max-kb", "0", "imagine: --max-kb must be >= 1, got 0\n"),
    ("out.png", "--max-kb", "-5", "imagine: --max-kb must be >= 1, got -5\n"),
]


def _fake_magick(monkeypatch, installed):
    """Fake ImageMagick below `fit`: `magick` is found only when `installed`, and
    every run writes its output file itself — never its parent directory.
    Returns the commands run."""
    calls = []
    monkeypatch.setattr(postprocess.shutil, "which",
                        lambda name: "/usr/bin/magick" if installed else None)

    def fake_run(cmd, capture_output=True, text=True):
        calls.append(cmd)
        Path(str(cmd[-1]).removeprefix("png8:")).write_bytes(FITTED_PNG)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(postprocess.subprocess, "run", fake_run)
    return calls


@pytest.mark.parametrize("dest_name,option,value,stderr", INVALID_FIT_OPTIONS)
def test_fit_invalid_option_is_a_usage_error_before_hash_or_magick(
        monkeypatch, tmp_path, capsys, dest_name, option, value, stderr):
    """Exit 2 with nothing run or written, even where ImageMagick is not installed."""
    src = _make_source(tmp_path, "in.png")
    out_dir = tmp_path / "nested" / "dir"
    calls = _fake_magick(monkeypatch, installed=False)
    monkeypatch.setattr(cli, "_file_sha256", lambda path: pytest.fail(f"hashed {path}"))
    assert cli.main(["fit", str(src), "-o", str(out_dir / dest_name), option, value]) == 2
    captured = capsys.readouterr()
    assert captured.err == stderr
    assert captured.out == ""
    assert calls == []
    assert not out_dir.exists()


def test_fit_creates_missing_output_directory(monkeypatch, tmp_path, capsys):
    src = _make_source(tmp_path, "in.png")
    out_dir = tmp_path / "nested" / "subdir"
    dest = out_dir / "out.png"
    calls = _fake_magick(monkeypatch, installed=True)
    assert cli.main(["fit", str(src), "-o", str(dest), "--size", "64x64"]) == 0
    output = Path(calls[0][-1])
    assert output.suffix == ".png" and output.parent.parent == out_dir
    assert calls == [[
        "magick", str(src), "-auto-orient", "-background", "none", "-resize", "64x64",
        "-gravity", "center", "-extent", "64x64", str(output),
    ]]
    captured = capsys.readouterr()
    assert captured.out == str(dest) + "\n"
    assert captured.err == ""
    assert dest.read_bytes() == FITTED_PNG
    assert sorted(p.name for p in out_dir.iterdir()) == ["out.png", "out.png.json"]
    meta = json.loads((out_dir / "out.png.json").read_text())
    assert meta["operation"] == "fit"
    assert meta["size"] == "64x64"
    assert meta["source"] == str(src)
