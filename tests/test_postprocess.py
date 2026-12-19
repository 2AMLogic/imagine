"""Postprocess (`fit`) tests. `magick` is faked everywhere; no ImageMagick needed."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from imagine import postprocess


def _patch_which(monkeypatch, value):
    monkeypatch.setattr(postprocess.shutil, "which", lambda name: value)


def _fake_magick(monkeypatch, dest: Path, initial_size: int, colors_size: int):
    """Fake `subprocess.run`: the resize pass writes `dest` at `initial_size`;
    every `-colors` pass shrinks it to `colors_size`. Returns commands seen."""
    calls: list[list[str]] = []

    def fake_run(cmd, capture_output=True, text=True):
        calls.append(cmd)
        if str(cmd[-1]).startswith("png8:"):
            Path(str(cmd[-1])[len("png8:"):]).write_bytes(b"x" * colors_size)
        else:
            dest.write_bytes(b"x" * initial_size)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(postprocess.subprocess, "run", fake_run)
    return calls


def _color_steps(calls):
    return [c[c.index("-colors") + 1] for c in calls if "-colors" in c]


@pytest.mark.parametrize("size", ["320x132", "３２０x１３２"])
def test_contain_png_args(tmp_path, monkeypatch, size):
    src = tmp_path / "src.png"
    dest = tmp_path / "out.png"
    _patch_which(monkeypatch, "/usr/bin/magick")
    calls = _fake_magick(monkeypatch, dest, 100, 100)
    postprocess.fit(src, dest, size=size)
    assert calls == [[
        "magick", str(src), "-background", "none", "-resize", "320x132",
        "-gravity", "center", "-extent", "320x132", str(dest),
    ]]


@pytest.mark.parametrize("size", ["320x132", "３２０x１３２"])
def test_cover_args_have_no_background(tmp_path, monkeypatch, size):
    src = tmp_path / "src.png"
    dest = tmp_path / "out.png"
    _patch_which(monkeypatch, "/usr/bin/magick")
    calls = _fake_magick(monkeypatch, dest, 100, 100)
    postprocess.fit(src, dest, size=size, mode="cover")
    assert calls == [[
        "magick", str(src), "-resize", "320x132^",
        "-gravity", "center", "-extent", "320x132", str(dest),
    ]]


def test_contain_background_by_dest_suffix(tmp_path, monkeypatch):
    src = tmp_path / "src.png"
    _patch_which(monkeypatch, "/usr/bin/magick")
    for suffix, bg, flatten in (
        (".jpg", "white", ["-alpha", "remove"]),
        (".png", "none", []),
        (".webp", "none", []),
        (".avif", "none", []),
        (".tif", "none", []),
        (".tiff", "none", []),
        (".gif", "white", ["-alpha", "remove"]),
    ):
        dest = tmp_path / f"out{suffix}"
        calls = _fake_magick(monkeypatch, dest, 100, 100)
        postprocess.fit(src, dest, size="320x132")
        assert calls == [[
            "magick", str(src), "-background", bg, "-resize", "320x132",
            "-gravity", "center", "-extent", "320x132", *flatten, str(dest),
        ]], f"{suffix}: {calls}"


def test_contain_no_suffix_dest_gets_alpha_remove(tmp_path, monkeypatch):
    src = tmp_path / "src.png"
    dest = tmp_path / "out"
    _patch_which(monkeypatch, "/usr/bin/magick")
    calls = _fake_magick(monkeypatch, dest, 100, 100)
    postprocess.fit(src, dest, size="320x132")
    assert calls == [[
        "magick", str(src), "-background", "white", "-resize", "320x132",
        "-gravity", "center", "-extent", "320x132", "-alpha", "remove", str(dest),
    ]]


def test_contain_suffix_match_is_case_insensitive(tmp_path, monkeypatch):
    src = tmp_path / "src.png"
    _patch_which(monkeypatch, "/usr/bin/magick")
    for suffix, bg, flatten in (
        (".JPG", "white", ["-alpha", "remove"]),
        (".PNG", "none", []),
        (".AVIF", "none", []),
        (".TIF", "none", []),
        (".TIFF", "none", []),
    ):
        dest = tmp_path / f"out{suffix}"
        calls = _fake_magick(monkeypatch, dest, 100, 100)
        postprocess.fit(src, dest, size="320x132")
        assert calls == [[
            "magick", str(src), "-background", bg, "-resize", "320x132",
            "-gravity", "center", "-extent", "320x132", *flatten, str(dest),
        ]], f"{suffix}: {calls}"


def test_plain_passthrough_without_size_or_budget(tmp_path, monkeypatch):
    src = tmp_path / "src.png"
    dest = tmp_path / "out.jpg"
    _patch_which(monkeypatch, "/usr/bin/magick")
    calls = _fake_magick(monkeypatch, dest, 100, 100)
    postprocess.fit(src, dest)
    assert calls == [["magick", str(src), str(dest)]]


def test_under_budget_needs_no_extra_magick(tmp_path, monkeypatch):
    src = tmp_path / "src.png"
    dest = tmp_path / "out.png"
    _patch_which(monkeypatch, "/usr/bin/magick")
    calls = _fake_magick(monkeypatch, dest, 100, 100)
    postprocess.fit(src, dest, size="320x132", max_kb=1)
    assert len(calls) == 1
    assert _color_steps(calls) == []


def test_budget_walk_stops_at_first_success(tmp_path, monkeypatch):
    src = tmp_path / "src.png"
    dest = tmp_path / "out.png"
    _patch_which(monkeypatch, "/usr/bin/magick")
    calls = _fake_magick(monkeypatch, dest, initial_size=10_000, colors_size=100)
    postprocess.fit(src, dest, size="320x132", max_kb=2)
    assert _color_steps(calls) == ["255"]


def test_unmeetable_budget_tries_all_steps_and_reports(tmp_path, monkeypatch):
    src = tmp_path / "src.png"
    dest = tmp_path / "out.png"
    _patch_which(monkeypatch, "/usr/bin/magick")
    calls = _fake_magick(monkeypatch, dest, initial_size=10_000, colors_size=9_000)
    with pytest.raises(SystemExit) as exc:
        postprocess.fit(src, dest, size="320x132", max_kb=2)
    assert _color_steps(calls) == ["255", "128", "64", "32"]
    msg = str(exc.value)
    assert "could not get" in msg
    assert f"currently {9_000 // 1024} KB" in msg
    assert "--size" in msg


def test_missing_magick_message(tmp_path, monkeypatch):
    _patch_which(monkeypatch, None)
    with pytest.raises(SystemExit) as exc:
        postprocess.fit(tmp_path / "src.png", tmp_path / "out.png")
    assert "brew install imagemagick" in str(exc.value)


def test_non_png_dest_with_budget_refused_before_any_magick(tmp_path, monkeypatch):
    src = tmp_path / "src.png"
    dest = tmp_path / "out.jpg"
    _patch_which(monkeypatch, "/usr/bin/magick")
    calls = _fake_magick(monkeypatch, dest, 100, 100)
    with pytest.raises(SystemExit) as exc:
        postprocess.fit(src, dest, max_kb=30)
    assert ".jpg" in str(exc.value)
    assert calls == []
    assert not dest.exists()


def test_non_png_dest_without_extension_names_it(tmp_path, monkeypatch):
    _patch_which(monkeypatch, "/usr/bin/magick")
    dest = tmp_path / "out"
    with pytest.raises(SystemExit) as exc:
        postprocess.fit(tmp_path / "src.png", dest, max_kb=30)
    assert "no extension" in str(exc.value)


@pytest.mark.parametrize("size", [
    "invalid", "16:9", "1K", "320", "", "0x512", "512x0", "0x0",
])
def test_bad_size_refused_before_any_magick(tmp_path, monkeypatch, size):
    dest = tmp_path / "nested" / "out.png"
    _patch_which(monkeypatch, None)
    calls = _fake_magick(monkeypatch, dest, 100, 100)
    with pytest.raises(postprocess.UsageError) as exc:
        postprocess.fit(tmp_path / "src.png", dest, size=size)
    assert "--size" in str(exc.value) and f"'{size}'" in str(exc.value)
    assert calls == []
    assert not dest.parent.exists()


@pytest.mark.parametrize("max_kb", [0, -5])
@pytest.mark.parametrize("suffix", [".png", ".jpg"])
def test_nonpositive_budget_refused_before_any_magick(
        tmp_path, monkeypatch, max_kb, suffix):
    dest = tmp_path / "nested" / f"out{suffix}"
    _patch_which(monkeypatch, None)
    calls = _fake_magick(monkeypatch, dest, 100, 100)
    with pytest.raises(postprocess.UsageError) as exc:
        postprocess.fit(tmp_path / "src.png", dest, max_kb=max_kb)
    assert str(exc.value) == f"--max-kb must be >= 1, got {max_kb}"
    assert calls == []
    assert not dest.parent.exists()


def test_fit_creates_missing_dest_directory(tmp_path, monkeypatch):
    dest = tmp_path / "nested" / "dir" / "out.png"
    _patch_which(monkeypatch, "/usr/bin/magick")
    _fake_magick(monkeypatch, dest, 100, 100)
    assert postprocess.fit(tmp_path / "src.png", dest, size="64x64") == dest
    assert dest.read_bytes() == b"x" * 100
