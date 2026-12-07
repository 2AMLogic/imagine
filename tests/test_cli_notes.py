"""Applicability notes: options the selected provider will ignore.

Every case below is decided from `args` and `model.provider` before the
provider call, so both providers are fully mocked — no credential, no network.
"""

import pytest

from imagine import cli

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8

# The two pre-existing notes, byte-identical to pre-hoist output (AC5).
AR_IS_GEMINI = "imagine: note: --ar is a Gemini option; use --size WxH for Cloudflare models"
UNDOCUMENTED_AR = "imagine: note: '7:3' is not a documented aspect ratio; passing through"


def _gen_argv(out, *, model=None, size=None, param=None, ar=None, n=None,
              cf_account=None):
    """`gen` command line naming only the options a case sets; the rest are parser defaults."""
    argv = ["gen", "--out", str(out)]
    if model is not None:
        argv += ["--model", model]
    if size is not None:
        argv += ["--size", size]
    for pair in param or []:
        argv += ["--param", pair]
    if ar is not None:
        argv += ["--ar", ar]
    if n is not None:
        argv += ["--n", str(n)]
    if cf_account is not None:
        argv += ["--cf-account", cf_account]
    return argv + ["tiny red dot"]


@pytest.fixture
def run(monkeypatch):
    """Run `gen` through the CLI parser, both providers mocked; returns the exit code."""
    def _run(out, **kwargs):
        monkeypatch.setattr(cli.config, "gemini_key", lambda: "fake")
        monkeypatch.setattr(cli.gemini, "generate", lambda *a, **k: [PNG])
        monkeypatch.setattr(
            cli.config, "cloudflare_credentials", lambda acct: ("tok", "acct")
        )
        monkeypatch.setattr(cli.cf, "generate", lambda *a, **k: [PNG])
        return cli.main(_gen_argv(str(out), **kwargs))
    return _run


def _notes(err: str) -> list[str]:
    return [line for line in err.splitlines() if line.startswith("imagine: note: ")]


# --- the three newly-signalled cases -------------------------------------


def test_param_on_gemini_notes_once(run, tmp_path, capsys):
    assert run(tmp_path / "out.png", model="nano-banana", param=["steps=4"]) == 0
    notes = _notes(capsys.readouterr().err)
    assert notes == ["imagine: note: --param is a Cloudflare option; Gemini models ignore it"]
    # generation still proceeded: image and sidecar written
    assert (tmp_path / "out.png").read_bytes() == PNG
    assert (tmp_path / "out.png.json").exists()


def test_pixel_size_on_gemini_notes_once(run, tmp_path, capsys):
    assert run(tmp_path / "out.png", model="nano-banana", size="1920x1080") == 0
    notes = _notes(capsys.readouterr().err)
    assert notes == [
        "imagine: note: --size WxH is a Cloudflare option; "
        "use --size 1K/2K/4K for Gemini models"
    ]
    assert (tmp_path / "out.png").exists()


def test_image_size_on_cloudflare_notes_once(run, tmp_path, capsys):
    assert run(tmp_path / "out.png", model="flux-schnell", size="2K") == 0
    notes = _notes(capsys.readouterr().err)
    assert notes == [
        "imagine: note: --size 1K/2K/4K is a Gemini option; "
        "use --size WxH for Cloudflare models"
    ]
    assert (tmp_path / "out.png").exists()


# --- the newly-signalled --cf-account case -------------------------------


CF_ACCOUNT_NOTE = ("imagine: note: --cf-account is a Cloudflare option; "
                   "Gemini models ignore it")


def test_cf_account_on_gemini_notes_once(run, tmp_path, capsys):
    assert run(tmp_path / "out.png", model="nano-banana",
               cf_account="some-account") == 0
    notes = _notes(capsys.readouterr().err)
    assert notes == [CF_ACCOUNT_NOTE]
    # generation still proceeded: image and sidecar written
    assert (tmp_path / "out.png").read_bytes() == PNG
    assert (tmp_path / "out.png.json").exists()


def test_cf_account_noted_once_for_n3(run, tmp_path, capsys):
    assert run(tmp_path / "out.png", model="nano-banana",
               cf_account="some-account", n=3) == 0
    cap = capsys.readouterr()
    assert cap.err.count("imagine: note:") == 1
    assert len(cap.out.split()) == 3


def test_cf_account_with_other_dropped_options_notes_last(run, tmp_path, capsys):
    assert run(
        tmp_path / "out.png", model="nano-banana",
        param=["steps=4"], size="1920x1080", cf_account="some-account",
    ) == 0
    assert _notes(capsys.readouterr().err) == [
        "imagine: note: --param is a Cloudflare option; Gemini models ignore it",
        "imagine: note: --size WxH is a Cloudflare option; "
        "use --size 1K/2K/4K for Gemini models",
        CF_ACCOUNT_NOTE,
    ]


@pytest.mark.parametrize(
    "kwargs",
    [
        # the flag is consumed on the Cloudflare path, so stay silent
        {"model": "flux-schnell", "cf_account": "some-account"},
        # empty string is falsey — no note
        {"model": "nano-banana", "cf_account": ""},
    ],
)
def test_cf_account_no_note_when_not_dropped(run, tmp_path, capsys, kwargs):
    assert run(tmp_path / "out.png", **kwargs) == 0
    assert _notes(capsys.readouterr().err) == []


def test_env_only_cf_account_silent(run, monkeypatch, tmp_path, capsys):
    """`IMAGINE_CF_ACCOUNT` resolves inside cloudflare_credentials, never into
    args.cf_account — an ambient env default does not note."""
    monkeypatch.setenv("IMAGINE_CF_ACCOUNT", "some-account")
    assert run(tmp_path / "out.png", model="nano-banana") == 0
    assert _notes(capsys.readouterr().err) == []


# --- the two pre-existing notes, wording pinned (AC5) --------------------


def test_ar_on_cloudflare_wording_unchanged(run, tmp_path, capsys):
    assert run(tmp_path / "out.png", model="flux-schnell", ar="16:9") == 0
    assert _notes(capsys.readouterr().err) == [AR_IS_GEMINI]


def test_undocumented_ar_on_gemini_wording_unchanged(run, tmp_path, capsys):
    assert run(tmp_path / "out.png", model="nano-banana", ar="7:3") == 0
    assert _notes(capsys.readouterr().err) == [UNDOCUMENTED_AR]


# --- negative cases: the option applies, so stay silent ------------------


@pytest.mark.parametrize(
    "kwargs",
    [
        {"model": "nano-banana", "ar": "16:9", "size": "2K"},
        {"model": "flux-schnell", "size": "800x600", "param": ["steps=4"]},
        # a documented ratio at the far end of KNOWN_ASPECT_RATIOS
        {"model": "nano-banana", "ar": "21:9"},
        # no options at all
        {"model": "nano-banana"},
        {"model": "flux-schnell"},
    ],
)
def test_no_note_when_option_applies(run, tmp_path, capsys, kwargs):
    assert run(tmp_path / "out.png", **kwargs) == 0
    assert _notes(capsys.readouterr().err) == []


# --- once per invocation, not once per image ----------------------------


def test_ar_on_cloudflare_noted_once_for_n3(run, tmp_path, capsys):
    assert run(tmp_path / "out.png", model="flux-schnell", ar="16:9", n=3) == 0
    cap = capsys.readouterr()
    assert cap.err.count("imagine: note:") == 1
    # all three images were still produced
    assert len(cap.out.split()) == 3


def test_undocumented_ar_noted_once_for_n2(run, tmp_path, capsys):
    assert run(tmp_path / "out.png", model="nano-banana", ar="7:3", n=2) == 0
    cap = capsys.readouterr()
    assert cap.err.count("imagine: note:") == 1
    assert len(cap.out.split()) == 2


# --- several inapplicable options at once -------------------------------


def test_two_inapplicable_options_give_two_notes(run, tmp_path, capsys):
    assert run(
        tmp_path / "out.png", model="nano-banana", param=["steps=4"], size="1920x1080"
    ) == 0
    assert _notes(capsys.readouterr().err) == [
        "imagine: note: --param is a Cloudflare option; Gemini models ignore it",
        "imagine: note: --size WxH is a Cloudflare option; "
        "use --size 1K/2K/4K for Gemini models",
    ]


def test_three_inapplicable_options_on_gemini(run, tmp_path, capsys):
    assert run(
        tmp_path / "out.png",
        model="nano-banana", param=["steps=4"], size="1920x1080", ar="7:3",
    ) == 0
    assert _notes(capsys.readouterr().err) == [
        "imagine: note: --param is a Cloudflare option; Gemini models ignore it",
        "imagine: note: --size WxH is a Cloudflare option; "
        "use --size 1K/2K/4K for Gemini models",
        UNDOCUMENTED_AR,
    ]


def test_both_inapplicable_options_on_cloudflare(run, tmp_path, capsys):
    assert run(tmp_path / "out.png", model="flux-schnell", ar="7:3", size="4K") == 0
    assert _notes(capsys.readouterr().err) == [
        AR_IS_GEMINI,
        "imagine: note: --size 1K/2K/4K is a Gemini option; "
        "use --size WxH for Cloudflare models",
    ]


# --- raw provider ids route like aliases --------------------------------


@pytest.mark.parametrize(
    "model,kwargs,expected",
    [
        # registry model_ids
        ("@cf/leonardo/phoenix-1.0", {"size": "2K"},
         "imagine: note: --size 1K/2K/4K is a Gemini option; "
         "use --size WxH for Cloudflare models"),
        ("gemini-3-pro-image", {"param": ["steps=4"]},
         "imagine: note: --param is a Cloudflare option; Gemini models ignore it"),
        # ids absent from the registry, routed purely by shape
        ("@cf/some/unregistered-model", {"size": "2K"},
         "imagine: note: --size 1K/2K/4K is a Gemini option; "
         "use --size WxH for Cloudflare models"),
        ("gemini-99-future-image", {"param": ["steps=4"]},
         "imagine: note: --param is a Cloudflare option; Gemini models ignore it"),
    ],
)
def test_raw_ids_get_the_right_note(run, tmp_path, capsys, model, kwargs, expected):
    assert run(tmp_path / "out.png", model=model, **kwargs) == 0
    assert _notes(capsys.readouterr().err) == [expected]


# --- interaction with existing failure paths ----------------------------


def test_missing_gemini_credential_still_exits(monkeypatch, tmp_path, capsys):
    """The note now precedes the credential error; the error still fires."""
    monkeypatch.setattr(cli.config, "gemini_key", lambda: "")
    monkeypatch.setattr(cli.gemini, "generate", lambda *a, **k: [PNG])
    with pytest.raises(SystemExit) as excinfo:
        cli.main(_gen_argv(tmp_path / "out.png", model="nano-banana", param=["steps=4"]))
    assert "Gemini credentials not found" in str(excinfo.value)
    err = capsys.readouterr().err
    assert _notes(err) == [
        "imagine: note: --param is a Cloudflare option; Gemini models ignore it"
    ]
    assert not (tmp_path / "out.png").exists()


def test_missing_cloudflare_credential_still_exits(monkeypatch, tmp_path):
    monkeypatch.setattr(cli.config, "cloudflare_credentials", lambda acct: (None, None))
    monkeypatch.setattr(cli.config, "cloudflare_accounts", lambda: [])
    monkeypatch.setattr(cli.cf, "generate", lambda *a, **k: [PNG])
    with pytest.raises(SystemExit) as excinfo:
        cli.main(_gen_argv(tmp_path / "out.png", model="flux-schnell", ar="16:9"))
    assert "Cloudflare credentials not found" in str(excinfo.value)


def test_bad_param_raises_before_any_note(monkeypatch, tmp_path, capsys):
    """`--param` with no `=` keeps raising before note logic runs."""
    monkeypatch.setattr(cli.config, "gemini_key", lambda: "fake")
    monkeypatch.setattr(cli.gemini, "generate", lambda *a, **k: [PNG])
    with pytest.raises(SystemExit) as excinfo:
        cli.main(_gen_argv(tmp_path / "out.png", model="nano-banana",
                           param=["steps"], size="1920x1080"))
    assert "--param expects key=value" in str(excinfo.value)
    assert _notes(capsys.readouterr().err) == []


# --- edit goes through the same path ------------------------------------


def test_edit_gets_the_same_notes(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli.config, "gemini_key", lambda: "fake")
    monkeypatch.setattr(cli.gemini, "generate", lambda *a, **k: [PNG])
    source = tmp_path / "in.png"
    source.write_bytes(PNG)
    assert cli.main(["edit", str(source), "make it blue", "--model", "nano-banana",
                     "--size", "1920x1080",
                     "--out", str(tmp_path / "out.png")]) == 0
    assert _notes(capsys.readouterr().err) == [
        "imagine: note: --size WxH is a Cloudflare option; "
        "use --size 1K/2K/4K for Gemini models"
    ]


def test_edit_gets_the_cf_account_note(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli.config, "gemini_key", lambda: "fake")
    monkeypatch.setattr(cli.gemini, "generate", lambda *a, **k: [PNG])
    source = tmp_path / "in.png"
    source.write_bytes(PNG)
    assert cli.main(["edit", str(source), "make it blue", "--model", "nano-banana",
                     "--size", "1920x1080", "--cf-account", "some-account",
                     "--out", str(tmp_path / "out.png")]) == 0
    assert _notes(capsys.readouterr().err) == [
        "imagine: note: --size WxH is a Cloudflare option; "
        "use --size 1K/2K/4K for Gemini models",
        CF_ACCOUNT_NOTE,
    ]
