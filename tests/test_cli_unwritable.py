"""Output paths that cannot be written: refused before the call, rescued after it."""

import errno
import json
import os
import stat
import tempfile
from pathlib import Path

import pytest

from imagine import cli

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 8

needs_permissions = pytest.mark.skipif(
    not hasattr(os, "geteuid") or os.geteuid() == 0,
    reason="permission bits do not stop this user",
)


@pytest.fixture
def work(tmp_path, monkeypatch):
    """An empty current directory, with the system temp folder redirected beside it."""
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))
    (tmp_path / "work").mkdir()
    monkeypatch.chdir(tmp_path / "work")
    yield Path(".")
    for path in (tmp_path / "work").rglob("*"):
        if not path.is_symlink():
            path.chmod(0o700)  # let pytest clean up


@pytest.fixture
def provider(monkeypatch):
    """Stub both credentials and `generate`; returns the list of calls made."""
    calls = []

    def install(batch=(PNG,), during=None):
        def generate(*args, **kwargs):
            calls.append(args)
            if during:
                during(len(calls))
            return list(batch)

        monkeypatch.setattr(cli.config, "gemini_key", lambda: "fake")
        monkeypatch.setattr(cli.gemini, "generate", generate)
        return calls

    return install


def _snapshot():
    """Everything below the current directory, with contents and modification times."""
    return {
        str(path): (path.lstat().st_mtime_ns, path.read_bytes() if path.is_file() else None)
        for path in Path(".").rglob("*")
    }


def _read_only(path: Path, content: str = "old") -> None:
    path.write_text(content)
    path.chmod(0o400)


def _read_only_dir(name: str) -> None:
    Path(name).mkdir()
    Path(name).chmod(0o500)


def _file_parent():
    Path("f").write_text("x")


# (setup, -o value or None for the default name, --n)
REFUSED = [
    pytest.param(lambda: _read_only_dir("ro"), "ro/a.png", 1,
                 id="read-only-folder", marks=needs_permissions),
    pytest.param(lambda: _read_only_dir("ro"), "ro/new/a.png", 1,
                 id="folder-cannot-be-created", marks=needs_permissions),
    pytest.param(lambda: _read_only_dir("ro"), "ro/a.png", 2,
                 id="read-only-folder-batch", marks=needs_permissions),
    pytest.param(_file_parent, "f/a.png", 1, id="parent-is-file"),
    pytest.param(_file_parent, "f/new/a.png", 1, id="ancestor-is-file"),
    pytest.param(lambda: Path("d.png").mkdir(), "d.png", 1, id="directory"),
    pytest.param(lambda: Path("d.png").mkdir(), "d.png", 2, id="directory-batch"),
    pytest.param(lambda: Path("d").mkdir(), "d", 1, id="directory-no-extension"),
    pytest.param(lambda: Path("d").mkdir(), "d/", 2, id="directory-no-extension-batch"),
    pytest.param(lambda: None, ".", 1, id="current-directory"),
    pytest.param(lambda: _read_only(Path("rf.png")), "rf.png", 1,
                 id="read-only-target", marks=needs_permissions),
    pytest.param(lambda: _read_only(Path("x-2.png")), "x.png", 2,
                 id="read-only-numbered-target", marks=needs_permissions),
    pytest.param(lambda: _read_only(Path("s.png.json")), "s.png", 1,
                 id="read-only-sidecar", marks=needs_permissions),
    pytest.param(lambda: Path("s.png.json").mkdir(), "s.png", 1, id="sidecar-is-directory"),
    pytest.param(lambda: Path("x-2.png.json").mkdir(), "x.png", 2,
                 id="numbered-sidecar-is-directory"),
    pytest.param(lambda: Path("l.png").symlink_to("gone/a.png"), "l.png", 1,
                 id="symlink-into-missing-folder"),
    pytest.param(lambda: Path(".").chmod(0o500), None, 1,
                 id="default-name-read-only-cwd", marks=needs_permissions),
    pytest.param(lambda: None, "n" * 300 + ".png", 1, id="name-too-long"),
]


@pytest.mark.parametrize("command", ["gen", "edit"])
@pytest.mark.parametrize("setup,out,n", REFUSED)
def test_refused_before_any_call(work, provider, capsys, command, setup, out, n):
    ref = work.resolve().parent / "ref.png"
    ref.write_bytes(PNG)
    calls = provider()
    setup()
    before = _snapshot()
    argv = [command, "a dot"] if command == "gen" else [command, str(ref), "a dot"]
    argv += ["--n", str(n), "--json"] + ([] if out is None else ["-o", out])

    with pytest.raises(SystemExit) as exit_info:
        cli.main(argv)

    assert str(exit_info.value).startswith("imagine: cannot write ")
    assert calls == []
    assert capsys.readouterr().out == ""
    assert _snapshot() == before


@pytest.mark.parametrize("out", ["a.png", "new/deeper/a.png", "new/../a.png"])
def test_writable_path_is_accepted_and_leaves_only_the_pair(work, provider, out):
    calls = provider()
    assert cli.main(["gen", "a dot", "-o", out]) == 0
    assert len(calls) == 1
    assert sorted(p.name for p in work.rglob("*") if p.is_file()) == ["a.png", "a.png.json"]


def test_check_does_not_touch_an_existing_pair(work, provider):
    Path("a.png").write_bytes(b"old image")
    Path("a.png.json").write_text("old record")
    before = _snapshot()

    def fail(call):
        raise RuntimeError("provider down")

    provider(during=fail)
    with pytest.raises(RuntimeError):
        cli.main(["gen", "a dot", "-o", "a.png"])
    assert _snapshot() == before


def _rescued() -> list[Path]:
    return sorted(Path(tempfile.tempdir).glob("imagine-*/image*[!n]"))


def _assert_private_pair(image: Path, data: bytes) -> None:
    assert image.read_bytes() == data
    assert stat.S_IMODE(image.parent.stat().st_mode) & 0o077 == 0
    assert json.loads(cli._sidecar_path(image).read_text())["prompt"] == "a dot"


@pytest.mark.parametrize("blocked", ["a.png", "a.png.json"])
def test_late_failure_saves_the_image_privately(work, provider, capsys, blocked):
    """The path turns unwritable while the provider is working."""
    calls = provider(during=lambda call: Path(blocked).mkdir())

    with pytest.raises(SystemExit) as exit_info:
        cli.main(["gen", "a dot", "-o", "a.png", "--json"])

    assert exit_info.value.code == 1
    assert len(calls) == 1
    [image] = _rescued()
    _assert_private_pair(image, PNG)
    cap = capsys.readouterr()
    assert cap.out == ""
    assert cap.err.startswith("imagine: cannot write a.png: ")
    assert f"image saved to {image}" in cap.err


def _disk_full(monkeypatch, keep_temp: bool):
    real = Path.write_bytes

    def write_bytes(self, data):
        if keep_temp and self.is_relative_to(tempfile.tempdir):
            return real(self, data)
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(Path, "write_bytes", write_bytes)


def test_full_disk_uses_the_temp_folder_with_the_real_extension(
        work, provider, capsys, monkeypatch):
    provider(batch=[JPEG])
    _disk_full(monkeypatch, keep_temp=True)

    with pytest.raises(SystemExit):
        cli.main(["gen", "a dot", "-o", "a.png"])

    [image] = _rescued()
    assert image.suffix == ".jpg"
    _assert_private_pair(image, JPEG)
    cap = capsys.readouterr()
    assert cap.out == ""
    assert "No space left on device" in cap.err
    assert "wrote" not in cap.err


def test_failed_rescue_says_the_image_is_lost(work, provider, capsys, monkeypatch):
    provider()
    _disk_full(monkeypatch, keep_temp=False)

    with pytest.raises(SystemExit) as exit_info:
        cli.main(["gen", "a dot", "-o", "a.png"])

    assert exit_info.value.code == 1
    cap = capsys.readouterr()
    assert cap.out == ""
    assert "saving it to a temporary folder also failed" in cap.err
    assert "the image is lost" in cap.err


@pytest.mark.parametrize("command", ["gen", "edit"])
@pytest.mark.parametrize("json_out", [False, True])
def test_batch_reports_earlier_images_and_stops_paying(
        work, provider, capsys, command, json_out):
    Path("ref.png").write_bytes(PNG)

    def block_second(call):
        if call == 2:
            Path("x-2.png").mkdir()

    calls = provider(during=block_second)
    argv = [command, "a dot"] if command == "gen" else [command, "ref.png", "a dot"]
    argv += ["-o", "x.png", "--n", "3"] + (["--json"] if json_out else [])

    with pytest.raises(SystemExit) as exit_info:
        cli.main(argv)

    assert exit_info.value.code == 1
    assert len(calls) == 2
    assert len(_rescued()) == 1
    cap = capsys.readouterr()
    if json_out:
        assert [r["path"] for r in json.loads(cap.out)] == ["x-1.png"]
    else:
        assert cap.out == "x-1.png\n"
    assert "imagine: 1 of 3 images written" in cap.err


def test_every_image_of_one_call_is_saved_or_written(work, provider, capsys):
    """All images of a returned call are paid for, so one failure drops none."""
    provider(batch=[PNG, PNG + b"2", PNG + b"3"], during=lambda call: Path("x-1.png").mkdir())

    with pytest.raises(SystemExit):
        cli.main(["gen", "a dot", "-o", "x.png"])

    [image] = _rescued()
    assert image.read_bytes() == PNG
    assert Path("x-2.png").read_bytes() == PNG + b"2"
    assert Path("x-3.png").read_bytes() == PNG + b"3"
    assert capsys.readouterr().out == "x-2.png\nx-3.png\n"
