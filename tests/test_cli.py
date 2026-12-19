import argparse

import pytest

from imagine import cli, config


def _isolate(monkeypatch, tmp_path):
    store = tmp_path / ".cloudflare"
    monkeypatch.setattr(config, "CLOUDFLARE_STORE", store)
    monkeypatch.setattr(config, "CONFIG_ENV", tmp_path / "no-config-env")
    for name in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID",
                 "IMAGINE_CF_ACCOUNT", "GEMINI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(cli.gemini, "check", lambda *a, **k: None)
    monkeypatch.setattr(cli.cf, "check", lambda *a, **k: None)
    return store


def _add_account(store, name):
    d = store / name
    d.mkdir(parents=True)
    (d / "workers-ai.env").write_text("CLOUDFLARE_API_TOKEN=tok\nCLOUDFLARE_ACCOUNT_ID=acct\n")


def _cf_line(out):
    return next(line for line in out.splitlines() if line.startswith("cloudflare"))


def _gemini_line(out):
    return next(line for line in out.splitlines() if line.startswith("gemini"))


def test_doctor_needs_account(monkeypatch, tmp_path, capsys):
    store = _isolate(monkeypatch, tmp_path)
    _add_account(store, "2amlogic")
    _add_account(store, "other")
    (store / "empty").mkdir()  # no workers-ai.env: not counted
    rc = cli.cmd_doctor(argparse.Namespace(cf_account=None))
    line = _cf_line(capsys.readouterr().out)
    assert rc == 1
    assert "NEEDS ACCOUNT" in line and "MISSING" not in line
    assert "2amlogic, other" in line and "empty" not in line
    assert "--cf-account" in line and "IMAGINE_CF_ACCOUNT" in line
    assert "even with a single account" in line


def test_doctor_missing_when_no_credentials(monkeypatch, tmp_path, capsys):
    _isolate(monkeypatch, tmp_path)
    rc = cli.cmd_doctor(argparse.Namespace(cf_account=None))
    line = _cf_line(capsys.readouterr().out)
    assert rc == 1
    assert "MISSING" in line and "NEEDS ACCOUNT" not in line


def test_doctor_account_selected_ok(monkeypatch, tmp_path, capsys):
    store = _isolate(monkeypatch, tmp_path)
    _add_account(store, "2amlogic")
    cli.cmd_doctor(argparse.Namespace(cf_account="2amlogic"))
    assert _cf_line(capsys.readouterr().out).split() == ["cloudflare", "OK"]


def _gen_argv():
    """`gen` command line on a Cloudflare model."""
    return ["gen", "--model", "flux-schnell", "tiny red dot"]


def test_gen_needs_account_names_selection_guidance(monkeypatch, tmp_path):
    """gen must emit the post-#4 selection guidance, not the superseded wording."""
    store = _isolate(monkeypatch, tmp_path)
    _add_account(store, "2amlogic")
    with pytest.raises(SystemExit) as excinfo:
        cli.main(_gen_argv())
    message = str(excinfo.value)
    assert "Cloudflare credentials not found" in message
    assert "2amlogic" in message
    assert "--cf-account" in message and "IMAGINE_CF_ACCOUNT" in message
    assert "even with a single account" in message
    assert "accounts with workers-ai.env" not in message  # the pre-#4 wording


def test_gen_missing_points_at_the_token_file(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    with pytest.raises(SystemExit) as excinfo:
        cli.main(_gen_argv())
    message = str(excinfo.value)
    assert "~/.cloudflare/<account>/workers-ai.env" in message
    assert "CLOUDFLARE_API_TOKEN" in message and "CLOUDFLARE_ACCOUNT_ID" in message
    assert "IMAGINE_CF_ACCOUNT" not in message  # nothing to select


def test_doctor_and_gen_share_one_hint(monkeypatch, tmp_path, capsys):
    """The two surfaces format one helper result; they cannot drift apart."""
    store = _isolate(monkeypatch, tmp_path)
    _add_account(store, "2amlogic")
    status, hint = cli._cloudflare_missing(config.cloudflare_accounts())
    cli.cmd_doctor(argparse.Namespace(cf_account=None))
    assert _cf_line(capsys.readouterr().out) == f"cloudflare  {status}  {hint}"
    with pytest.raises(SystemExit) as excinfo:
        cli.main(_gen_argv())
    assert str(excinfo.value) == f"imagine: Cloudflare credentials not found; {hint}"


def test_doctor_and_gen_share_one_gemini_hint(monkeypatch, tmp_path, capsys):
    """The two surfaces format one helper result; they cannot drift apart."""
    _isolate(monkeypatch, tmp_path)
    status, hint = cli._gemini_missing()
    assert status == "MISSING"
    assert "GEMINI_API_KEY" in hint and "~/.config/imagine/env" in hint
    assert "https://aistudio.google.com/apikey" in hint
    cli.cmd_doctor(argparse.Namespace(cf_account=None))
    assert _gemini_line(capsys.readouterr().out) == f"gemini      {status}  {hint}"
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["gen", "--model", "nano-banana", "tiny red dot"])
    assert str(excinfo.value) == f"imagine: Gemini credentials not found; {hint}"


PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8

GENERATION_ROUTES = [
    ("gen", "nano-banana"), ("gen", "flux-schnell"),
    ("edit", "nano-banana"), ("edit", "flux-2-dev"),
]


@pytest.fixture
def no_provider_access(monkeypatch):
    """Credential and provider stubs that fail the test if anything reaches them."""

    def _forbidden(name):
        def _stub(*args, **kwargs):
            raise AssertionError(f"{name} was called")
        return _stub

    monkeypatch.setattr(cli.config, "gemini_key", _forbidden("config.gemini_key"))
    monkeypatch.setattr(
        cli.config, "cloudflare_credentials", _forbidden("config.cloudflare_credentials"))
    monkeypatch.setattr(cli.gemini, "generate", _forbidden("gemini.generate"))
    monkeypatch.setattr(cli.cf, "generate", _forbidden("cf.generate"))


def _usage_error(capsys, argv):
    """Run argv; return stderr once it has exited 2 with nothing on stdout."""
    code = cli.main(argv)
    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    return captured.err


def _generation_argv(command, tmp_path, model, *options):
    """`gen` / `edit` command line, plus the directory its output would land in."""
    out_dir = tmp_path / "nested"
    if command == "edit":
        source = tmp_path / "in.png"
        source.write_bytes(PNG)
        head = ["edit", str(source), "make it blue"]
    else:
        head = ["gen", "tiny red dot"]
    argv = [*head, "--model", model, *options, "--out", str(out_dir / "out.png")]
    return argv, out_dir


@pytest.mark.parametrize("n", [0, -1])
@pytest.mark.parametrize("command,model", GENERATION_ROUTES)
def test_nonpositive_n_is_a_usage_error(
        no_provider_access, capsys, tmp_path, command, model, n):
    argv, out_dir = _generation_argv(command, tmp_path, model, "--n", str(n))
    assert _usage_error(capsys, argv) == f"imagine: --n must be >= 1, got {n}\n"
    assert not out_dir.exists()


@pytest.mark.parametrize("size", ["0x512", "512x0", "0x0"])
@pytest.mark.parametrize("command,model", GENERATION_ROUTES)
def test_zero_dimension_size_is_a_usage_error(
        no_provider_access, capsys, tmp_path, command, model, size):
    argv, out_dir = _generation_argv(command, tmp_path, model, "--size", size)
    stderr = _usage_error(capsys, argv)
    assert stderr == f"imagine: --size dimensions must be >= 1, got '{size}'\n"
    assert not out_dir.exists()


@pytest.mark.parametrize("command,model", GENERATION_ROUTES)
def test_malformed_size_is_a_usage_error(
        no_provider_access, capsys, tmp_path, command, model):
    argv, out_dir = _generation_argv(command, tmp_path, model, "--size", "large")
    stderr = _usage_error(capsys, argv)
    assert stderr == "imagine: --size must be 1K/2K/4K or WxH, got 'large'\n"
    assert not out_dir.exists()


@pytest.mark.parametrize("size,expected", [
    ("2k", ("2K", None, None)),
    ("4K", ("4K", None, None)),
    ("1024X768", (None, 1024, 768)),
    ("1x1", (None, 1, 1)),
])
def test_size_args_keeps_tokens_and_positive_pixel_dimensions(size, expected):
    assert cli._size_args(size) == expected
