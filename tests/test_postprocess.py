"""Postprocess (`fit`) tests. `magick` is faked everywhere; no ImageMagick needed."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from imagine import cli, postprocess


def _patch_which(monkeypatch, value):
    monkeypatch.setattr(postprocess.shutil, "which", lambda name: value)


def _fake_magick(monkeypatch, initial_size: int, colors_size: int):
    """Fake `subprocess.run`: the resize pass writes its output at `initial_size`;
    every `-colors` pass writes its own at `colors_size`. Returns commands seen."""
    calls: list[list[str]] = []

    def fake_run(cmd, capture_output=True, text=True):
        calls.append(cmd)
        size = colors_size if "-colors" in cmd else initial_size
        Path(str(cmd[-1]).removeprefix("png8:")).write_bytes(b"x" * size)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(postprocess.subprocess, "run", fake_run)
    return calls


def _output_for(call, dest: Path) -> str:
    """The output argument of `call`, checked to be a temporary file that keeps
    `dest`'s extension, in a directory of its own beside `dest`."""
    out = Path(call[-1])
    assert out.suffix == dest.suffix
    assert out.parent.parent == dest.parent
    assert out.parent.name.startswith(".imagine-fit-")
    return call[-1]


def _color_steps(calls):
    return [c[c.index("-colors") + 1] for c in calls if "-colors" in c]


@pytest.mark.parametrize("size", ["320x132", "３２０x１３２"])
def test_contain_png_args(tmp_path, monkeypatch, size):
    src = tmp_path / "src.png"
    dest = tmp_path / "out.png"
    _patch_which(monkeypatch, "/usr/bin/magick")
    calls = _fake_magick(monkeypatch, 100, 100)
    postprocess.fit(src, dest, size=size)
    assert calls == [[
        "magick", str(src), "-auto-orient", "-background", "none", "-resize", "320x132",
        "-gravity", "center", "-extent", "320x132", _output_for(calls[0], dest),
    ]]


@pytest.mark.parametrize("size", ["320x132", "３２０x１３２"])
def test_cover_args_have_no_background(tmp_path, monkeypatch, size):
    src = tmp_path / "src.png"
    dest = tmp_path / "out.png"
    _patch_which(monkeypatch, "/usr/bin/magick")
    calls = _fake_magick(monkeypatch, 100, 100)
    postprocess.fit(src, dest, size=size, mode="cover")
    assert calls == [[
        "magick", str(src), "-auto-orient", "-resize", "320x132^",
        "-gravity", "center", "-extent", "320x132", _output_for(calls[0], dest),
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
        calls = _fake_magick(monkeypatch, 100, 100)
        postprocess.fit(src, dest, size="320x132")
        assert calls == [[
            "magick", str(src), "-auto-orient", "-background", bg, "-resize", "320x132",
            "-gravity", "center", "-extent", "320x132", *flatten, _output_for(calls[0], dest),
        ]], f"{suffix}: {calls}"


def test_contain_no_suffix_dest_gets_alpha_remove(tmp_path, monkeypatch):
    src = tmp_path / "src.png"
    dest = tmp_path / "out"
    _patch_which(monkeypatch, "/usr/bin/magick")
    calls = _fake_magick(monkeypatch, 100, 100)
    postprocess.fit(src, dest, size="320x132")
    assert calls == [[
        "magick", str(src), "-auto-orient", "-background", "white", "-resize", "320x132",
        "-gravity", "center", "-extent", "320x132", "-alpha", "remove", _output_for(calls[0], dest),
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
        calls = _fake_magick(monkeypatch, 100, 100)
        postprocess.fit(src, dest, size="320x132")
        assert calls == [[
            "magick", str(src), "-auto-orient", "-background", bg, "-resize", "320x132",
            "-gravity", "center", "-extent", "320x132", *flatten, _output_for(calls[0], dest),
        ]], f"{suffix}: {calls}"


def test_fit_without_size_or_budget_only_auto_orients(tmp_path, monkeypatch):
    src = tmp_path / "src.png"
    dest = tmp_path / "out.jpg"
    _patch_which(monkeypatch, "/usr/bin/magick")
    calls = _fake_magick(monkeypatch, 100, 100)
    postprocess.fit(src, dest)
    assert calls == [["magick", str(src), "-auto-orient", _output_for(calls[0], dest)]]


def test_under_budget_needs_no_extra_magick(tmp_path, monkeypatch):
    src = tmp_path / "src.png"
    dest = tmp_path / "out.png"
    _patch_which(monkeypatch, "/usr/bin/magick")
    calls = _fake_magick(monkeypatch, 100, 100)
    postprocess.fit(src, dest, size="320x132", max_kb=1)
    assert len(calls) == 1
    assert _color_steps(calls) == []


def test_budget_walk_stops_at_first_success(tmp_path, monkeypatch):
    src = tmp_path / "src.png"
    dest = tmp_path / "out.png"
    _patch_which(monkeypatch, "/usr/bin/magick")
    calls = _fake_magick(monkeypatch, initial_size=10_000, colors_size=100)
    postprocess.fit(src, dest, size="320x132", max_kb=2)
    assert _color_steps(calls) == ["255"]


def test_unmeetable_budget_tries_all_steps_and_reports(tmp_path, monkeypatch):
    src = tmp_path / "src.png"
    dest = tmp_path / "out.png"
    _patch_which(monkeypatch, "/usr/bin/magick")
    calls = _fake_magick(monkeypatch, initial_size=10_000, colors_size=9_000)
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
    calls = _fake_magick(monkeypatch, 100, 100)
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
    calls = _fake_magick(monkeypatch, 100, 100)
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
    calls = _fake_magick(monkeypatch, 100, 100)
    with pytest.raises(postprocess.UsageError) as exc:
        postprocess.fit(tmp_path / "src.png", dest, max_kb=max_kb)
    assert str(exc.value) == f"--max-kb must be >= 1, got {max_kb}"
    assert calls == []
    assert not dest.parent.exists()


def test_fit_creates_missing_dest_directory(tmp_path, monkeypatch):
    dest = tmp_path / "nested" / "dir" / "out.png"
    _patch_which(monkeypatch, "/usr/bin/magick")
    _fake_magick(monkeypatch, 100, 100)
    assert postprocess.fit(tmp_path / "src.png", dest, size="64x64") == dest
    assert dest.read_bytes() == b"x" * 100


# --- the destination changes only when the whole fit succeeds (issue #98) ---

SOURCE = b"source bytes " * 1000
PREVIOUS = b"previous output"
STEPS = [255, 128, 64, 32]
OVER = 9_000  # bytes; over a 2 KB budget
UNDER = 100


def _scripted_magick(monkeypatch, sizes=None, fail_at=None):
    """Fake `magick` writing a distinct file per step: `sizes` maps a colour
    count (None for the resize pass) to the output size, OVER by default.
    Call number `fail_at` leaves a partial file and exits non-zero. Returns the
    commands run and the bytes each one read."""
    calls: list[list[str]] = []
    inputs: list[bytes] = []
    _patch_which(monkeypatch, "/usr/bin/magick")

    def fake_run(cmd, capture_output=True, text=True):
        colors = int(cmd[cmd.index("-colors") + 1]) if "-colors" in cmd else None
        failed = len(calls) == fail_at
        calls.append(cmd)
        inputs.append(Path(cmd[1]).read_bytes())
        data = str(colors).encode().ljust((sizes or {}).get(colors, OVER), b".")
        Path(cmd[-1].removeprefix("png8:")).write_bytes(data)
        return SimpleNamespace(returncode=int(failed), stdout="", stderr="boom")

    monkeypatch.setattr(postprocess.subprocess, "run", fake_run)
    return calls, inputs


def _tree(root: Path) -> dict:
    """Every entry under `root` with its content, to show nothing changed."""
    return {
        str(p.relative_to(root)): p.read_bytes() if p.is_file() else None
        for p in root.rglob("*")
    }


@pytest.fixture
def src(tmp_path):
    path = tmp_path / "big.png"
    path.write_bytes(SOURCE)
    return path


def test_missed_budget_in_place_keeps_source_and_sidecar(tmp_path, monkeypatch, src):
    (tmp_path / "big.png.json").write_text('{"prompt": "owl"}\n')
    before = _tree(tmp_path)
    calls, _ = _scripted_magick(monkeypatch)
    with pytest.raises(SystemExit, match="could not get big.png under 2 KB"):
        cli.main(["fit", str(src), "--max-kb", "2", "-o", str(src)])
    assert len(calls) == 5
    assert _tree(tmp_path) == before


@pytest.mark.parametrize("existing", [None, PREVIOUS])
def test_missed_budget_leaves_the_destination_as_it_was(
        tmp_path, monkeypatch, src, existing):
    dest = tmp_path / "out.png"
    if existing is not None:
        dest.write_bytes(existing)
    before = _tree(tmp_path)
    _scripted_magick(monkeypatch)
    with pytest.raises(SystemExit, match="could not get out.png"):
        cli.main(["fit", str(src), "--max-kb", "2", "-o", str(dest)])
    assert _tree(tmp_path) == before


@pytest.mark.parametrize("in_place", [True, False])
@pytest.mark.parametrize("fail_at", range(len(STEPS) + 1))
def test_magick_failure_at_any_step_leaves_the_destination(
        tmp_path, monkeypatch, src, fail_at, in_place):
    dest = src if in_place else tmp_path / "out.png"
    if not in_place:
        dest.write_bytes(PREVIOUS)
    before = _tree(tmp_path)
    calls, _ = _scripted_magick(monkeypatch, fail_at=fail_at)
    with pytest.raises(SystemExit) as exc:
        postprocess.fit(src, dest, max_kb=2)
    subject = src if fail_at == 0 else dest
    assert str(exc.value) == f"imagine: magick {subject} failed: boom"
    assert len(calls) == fail_at + 1
    assert _tree(tmp_path) == before


def test_numbered_frames_instead_of_the_output_are_an_error_and_removed(
        tmp_path, monkeypatch, src):
    dest = tmp_path / "out.png"
    before = _tree(tmp_path)
    _patch_which(monkeypatch, "/usr/bin/magick")

    def fake_run(cmd, capture_output=True, text=True):
        out = Path(cmd[-1])
        for frame in range(2):
            out.with_name(f"{out.stem}-{frame}{out.suffix}").write_bytes(b"frame")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(postprocess.subprocess, "run", fake_run)
    with pytest.raises(SystemExit, match="did not write a single image for out.png"):
        postprocess.fit(src, dest)
    assert _tree(tmp_path) == before


def test_every_budget_step_reads_the_full_colour_image(tmp_path, monkeypatch, src):
    calls, inputs = _scripted_magick(monkeypatch, sizes={32: UNDER})
    postprocess.fit(src, tmp_path / "out.png", max_kb=2)
    assert _color_steps(calls) == ["255", "128", "64", "32"]
    full = calls[0][-1]
    assert [c[1] for c in calls[1:]] == [full] * len(STEPS)
    assert inputs[1:] == [b"None".ljust(OVER, b".")] * len(STEPS)
    assert (tmp_path / "out.png").read_bytes() == b"32".ljust(UNDER, b".")


def test_budget_met_at_128_colours_writes_image_and_sidecar_in_place(
        tmp_path, monkeypatch, src):
    calls, _ = _scripted_magick(monkeypatch, sizes={128: UNDER})
    assert cli.main(["fit", str(src), "--max-kb", "2", "-o", str(src)]) == 0
    assert _color_steps(calls) == ["255", "128"]
    fitted = b"128".ljust(UNDER, b".")
    assert src.read_bytes() == fitted
    meta = json.loads((tmp_path / "big.png.json").read_text())
    assert meta["source_sha256"] == hashlib.sha256(SOURCE).hexdigest()
    assert meta["sha256"] == hashlib.sha256(fitted).hexdigest()
    assert sorted(_tree(tmp_path)) == ["big.png", "big.png.json"]


@pytest.mark.parametrize("sizes", [{128: UNDER}, {}])
@pytest.mark.parametrize("target_exists", [True, False])
def test_symlink_destination_stays_a_link(
        tmp_path, monkeypatch, src, sizes, target_exists):
    """The link and its target are in different directories; the temporary
    files belong beside the target, which may be on another filesystem."""
    store = tmp_path / "store"
    store.mkdir()
    target = store / "blob"  # no extension: the format comes from the link name
    if target_exists:
        target.write_bytes(PREVIOUS)
    link = tmp_path / "out.png"
    link.symlink_to(Path("store") / "blob")
    before = _tree(tmp_path)
    calls, _ = _scripted_magick(monkeypatch, sizes=sizes)

    if sizes:
        postprocess.fit(src, link, max_kb=2)
        assert target.read_bytes() == b"128".ljust(UNDER, b".")
        assert sorted(_tree(tmp_path)) == ["big.png", "out.png", "store", "store/blob"]
    else:
        with pytest.raises(SystemExit, match="could not get out.png"):
            postprocess.fit(src, link, max_kb=2)
        assert _tree(tmp_path) == before
    assert link.is_symlink() and link.readlink() == Path("store") / "blob"
    output = Path(calls[0][-1])
    assert output.suffix == ".png" and output.parent.parent == store


@pytest.fixture
def umask_027():
    previous = os.umask(0o027)
    yield
    os.umask(previous)


@pytest.mark.parametrize("sizes", [{None: UNDER}, {64: UNDER}])
@pytest.mark.parametrize("existing_mode,expected", [(None, 0o640), (0o604, 0o604),
                                                    (0o755, 0o755)])
def test_destination_permission_bits(
        tmp_path, monkeypatch, src, umask_027, sizes, existing_mode, expected):
    dest = tmp_path / "out.png"
    if existing_mode is not None:
        dest.write_bytes(PREVIOUS)
        dest.chmod(existing_mode)
    _scripted_magick(monkeypatch, sizes=sizes)
    postprocess.fit(src, dest, max_kb=2)
    assert stat.S_IMODE(dest.stat().st_mode) == expected


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0,
                    reason="root can write a read-only file")
def test_read_only_destination_is_refused_before_any_magick(
        tmp_path, monkeypatch, src):
    dest = tmp_path / "out.png"
    dest.write_bytes(PREVIOUS)
    dest.chmod(0o444)
    calls, _ = _scripted_magick(monkeypatch, sizes={None: UNDER})
    with pytest.raises(SystemExit, match="is not writable"):
        postprocess.fit(src, dest)
    assert calls == []
    assert dest.read_bytes() == PREVIOUS


@pytest.mark.parametrize("kind", ["directory", "link loop"])
def test_destination_that_is_not_a_regular_file_is_refused(
        tmp_path, monkeypatch, src, kind):
    dest = tmp_path / "out.png"
    if kind == "directory":
        dest.mkdir()
    else:
        dest.symlink_to(dest.name)
    calls, _ = _scripted_magick(monkeypatch, sizes={None: UNDER})
    with pytest.raises(SystemExit, match="is not a regular file"):
        postprocess.fit(src, dest)
    assert calls == []
    assert dest.is_symlink() if kind == "link loop" else dest.is_dir()
