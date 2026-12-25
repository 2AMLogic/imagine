import json
from pathlib import Path

import pytest

from imagine import cli

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 8
WEBP = b"RIFF\x04\x00\x00\x00WEBPVP8 "
JUNK = b"not an image"


def _gen_argv(out, *, n=None, param=None, json_out=False, ar=None):
    """`gen` command line naming only the options a case sets; the rest are parser defaults."""
    argv = ["gen", "--out", str(out)]
    if n is not None:
        argv += ["--n", str(n)]
    for pair in param or []:
        argv += ["--param", pair]
    if ar is not None:
        argv += ["--ar", ar]
    if json_out:
        argv += ["--json"]
    return argv + ["tiny red dot"]


@pytest.fixture
def run(monkeypatch):
    def _run(out, batches, n=None, param=None, json_out=False, ar=None):
        monkeypatch.setattr(cli.config, "gemini_key", lambda: "fake")
        monkeypatch.setattr(cli.gemini, "generate", lambda *a, **k: list(batches))
        return cli.main(_gen_argv(out, n=n, param=param, json_out=json_out, ar=ar))
    return _run


@pytest.mark.parametrize(
    "data,fmt", [(PNG, "png"), (JPEG, "jpeg"), (WEBP, "webp"), (JUNK, "unknown"), (b"", "unknown")]
)
def test_sniff(data, fmt):
    assert cli._sniff_format(data) == fmt


def test_jpeg_renamed_with_sidecar(run, tmp_path, capsys):
    run(tmp_path / "out.png", [JPEG])
    cap = capsys.readouterr()
    real = tmp_path / "out.jpg"
    assert cap.out.strip() == str(real)
    assert "provider returned JPEG" in cap.err
    assert real.read_bytes() == JPEG
    assert not (tmp_path / "out.png").exists()
    meta = json.loads((tmp_path / "out.jpg.json").read_text())
    assert meta["format"] == "jpeg" and meta["mime"] == "image/jpeg"
    import hashlib
    assert meta["sha256"] == hashlib.sha256(JPEG).hexdigest()


def test_matching_extension_untouched_but_format_recorded(run, tmp_path, capsys):
    run(tmp_path / "out.png", [PNG])
    cap = capsys.readouterr()
    assert cap.out.strip() == str(tmp_path / "out.png")
    assert cap.err == ""
    meta = json.loads((tmp_path / "out.png.json").read_text())
    assert meta["format"] == "png" and meta["mime"] == "image/png"


def test_uppercase_and_jpeg_aliases(run, tmp_path):
    run(tmp_path / "a.PNG", [PNG])
    assert (tmp_path / "a.PNG").exists()
    run(tmp_path / "b.jpeg", [JPEG])
    assert (tmp_path / "b.jpeg").exists()
    run(tmp_path / "c.PNG", [JPEG])
    assert (tmp_path / "c.jpg").exists()


def test_no_extension_gets_real_one(run, tmp_path):
    run(tmp_path / "out", [WEBP])
    assert (tmp_path / "out.webp").read_bytes() == WEBP


def test_unknown_bytes_keep_requested_extension(run, tmp_path):
    run(tmp_path / "out.png", [JUNK])
    meta = json.loads((tmp_path / "out.png.json").read_text())
    assert meta["format"] == "unknown" and meta["mime"] is None


def test_directory_component_created(run, tmp_path):
    run(tmp_path / "sub" / "dir" / "x.png", [JPEG])
    assert (tmp_path / "sub" / "dir" / "x.jpg.json").exists()


def test_n_naming_uses_per_image_extension(run, tmp_path, capsys):
    run(tmp_path / "out.png", [JPEG, PNG])
    assert (tmp_path / "out-1.jpg").exists()
    assert (tmp_path / "out-2.png").exists()
    assert capsys.readouterr().out.split() == [
        str(tmp_path / "out-1.jpg"), str(tmp_path / "out-2.png")
    ]


# --- params provenance (issue #19) ---

# The sidecar key set before `params` was added; `params` must be additive.
BASE_RECORD_KEYS = {
    "tool", "provider", "model", "alias", "prompt", "refs", "aspect_ratio",
    "size", "format", "mime", "sha256", "created",
}


def _sidecar(tmp_path, name="out.png"):
    return json.loads((tmp_path / f"{name}.json").read_text())


def test_params_recorded_with_json_types(run, tmp_path):
    run(tmp_path / "out.png", [PNG], param=["steps=4", "sampler=euler"])
    meta = _sidecar(tmp_path)
    assert meta["params"] == {"steps": 4, "sampler": "euler"}
    assert isinstance(meta["params"]["steps"], int)
    assert isinstance(meta["params"]["sampler"], str)


def test_params_empty_dict_when_no_flags(run, tmp_path):
    run(tmp_path / "out.png", [PNG])
    meta = _sidecar(tmp_path)
    assert "params" in meta
    assert meta["params"] == {}


def test_params_in_json_record(run, tmp_path, capsys):
    run(tmp_path / "out.png", [PNG], param=["steps=4", "sampler=euler"], json_out=True)
    cap = capsys.readouterr()
    records = json.loads(cap.out)
    assert len(records) == 1
    assert records[0]["params"] == {"steps": 4, "sampler": "euler"}
    assert isinstance(records[0]["params"]["steps"], int)


def test_params_empty_in_json_record(run, tmp_path, capsys):
    run(tmp_path / "out.png", [PNG], json_out=True)
    records = json.loads(capsys.readouterr().out)
    assert records[0]["params"] == {}


# --- --json stdout contract (issue #31) ----------------------------------

# Without --json, stdout is the path stream, untouched by this change:
# test_jpeg_renamed_with_sidecar / test_n_naming_uses_per_image_extension
# assert one path line per image and nothing else.


def test_json_stdout_parses_with_applicability_note(run, tmp_path, capsys):
    """Probe A: --ar 99:1 on a Gemini model; the note goes to stderr only."""
    run(tmp_path / "out.png", [PNG], json_out=True, ar="99:1")
    cap = capsys.readouterr()
    records = json.loads(cap.out)
    assert records[0]["path"] == str(tmp_path / "out.png")
    assert "not a documented aspect ratio" in cap.err


def test_json_stdout_parses_with_format_fallback(run, tmp_path, capsys):
    """Probe B: JPEG bytes for -o out.png; record's path is the real .jpg."""
    run(tmp_path / "out.png", [JPEG], json_out=True)
    cap = capsys.readouterr()
    records = json.loads(cap.out)
    assert records[0]["path"] == str(tmp_path / "out.jpg")
    assert (tmp_path / "out.jpg").read_bytes() == JPEG
    assert "provider returned JPEG" in cap.err


def test_json_stdout_parses_with_bracket_in_path(run, tmp_path, capsys):
    """Probe C: '[' in the path; defeats any slice-from-'[' stderr workaround."""
    run(tmp_path / "c[draft].png", [JPEG], json_out=True)
    cap = capsys.readouterr()
    records = json.loads(cap.out)
    assert records[0]["path"] == str(tmp_path / "c[draft].jpg")
    assert (tmp_path / "c[draft].jpg").exists()


def test_json_n2_is_one_array_of_two_records(run, tmp_path, capsys):
    """--n > 1 with a note: one stderr note per invocation, one stdout array."""
    run(tmp_path / "out.png", [PNG], n=2, json_out=True, ar="99:1")
    cap = capsys.readouterr()
    records = json.loads(cap.out)  # a second array or stray line would fail here
    assert [r["path"] for r in records] == [
        str(tmp_path / "out-1.png"), str(tmp_path / "out-2.png")
    ]
    assert cap.err.count("imagine: note:") == 1


def test_json_unknown_format_record_on_stdout(run, tmp_path, capsys):
    run(tmp_path / "out.png", [JUNK], json_out=True)
    cap = capsys.readouterr()
    records = json.loads(cap.out)
    assert records[0]["path"] == str(tmp_path / "out.png")
    assert records[0]["format"] == "unknown" and records[0]["mime"] is None


def test_edit_json_stdout_parse(tmp_path, capsys, monkeypatch):
    """`edit` routes through _generate, so the stdout contract holds there too."""
    monkeypatch.setattr(cli.config, "gemini_key", lambda: "fake")
    monkeypatch.setattr(cli.gemini, "generate", lambda *a, **k: [PNG])
    (tmp_path / "in.png").write_bytes(PNG)
    assert cli.main(["edit", str(tmp_path / "in.png"), "brighten",
                     "--model", "nano-banana-pro",
                     "--out", str(tmp_path / "out.png"), "--json"]) == 0
    records = json.loads(capsys.readouterr().out)
    assert records[0]["path"] == str(tmp_path / "out.png")


def test_existing_sidecar_fields_unchanged(run, tmp_path):
    run(tmp_path / "out.png", [PNG])
    assert set(_sidecar(tmp_path)) == BASE_RECORD_KEYS | {"params"}


def test_params_nested_json_values_round_trip(run, tmp_path):
    run(tmp_path / "out.png", [PNG], param=['opts={"a":1}', "sizes=[1,2]"])
    meta = _sidecar(tmp_path)
    assert meta["params"] == {"opts": {"a": 1}, "sizes": [1, 2]}


def test_params_recorded_even_when_provider_never_receives_them(run, tmp_path, monkeypatch):
    """Gemini ignores --param; the sidecar records the request, not the wire payload."""
    seen = {}

    def _capture(*a, **k):
        seen.update(k)
        return [PNG]

    monkeypatch.setattr(cli.config, "gemini_key", lambda: "fake")
    monkeypatch.setattr(cli.gemini, "generate", _capture)
    cli.main(_gen_argv(tmp_path / "out.png", param=["steps=4"]))
    assert "params" not in seen
    assert _sidecar(tmp_path)["params"] == {"steps": 4}


def test_params_identical_across_n(run, tmp_path):
    run(tmp_path / "out.png", [PNG], n=2, param=["steps=4"])
    first = _sidecar(tmp_path, "out-1.png")
    second = _sidecar(tmp_path, "out-2.png")
    assert first["params"] == second["params"] == {"steps": 4}


# --- fit provenance sidecar (issue #21) ---

FIT_RECORD_KEYS = {
    "tool", "operation", "size", "max_kb", "mode", "source", "source_sha256",
    "sha256", "created", "source_record",
}


def test_fit_sidecar_fields_with_source_sidecar(fit_calls, fitted_png, tmp_path):
    import hashlib

    src = tmp_path / "photo.png"
    src.write_bytes(PNG)
    src.with_suffix(src.suffix + ".json").write_text(json.dumps({
        "prompt": "a tiny red dot", "provider": "gemini",
        "model": "gemini-2.5-flash-image", "alias": "nano-banana",
        "format": "png", "sha256": "deadbeef",
    }))
    assert cli.main(["fit", str(src), "--size", "320x132",
                     "--max-kb", "30", "--mode", "contain"]) == 0
    meta = json.loads((tmp_path / "photo-fit.png.json").read_text())
    assert set(meta) == FIT_RECORD_KEYS
    assert meta["tool"].startswith("imagine ")
    assert meta["operation"] == "fit"
    assert meta["size"] == "320x132"
    assert meta["max_kb"] == 30
    assert meta["mode"] == "contain"
    assert meta["source"] == str(src)
    assert meta["source_sha256"] == hashlib.sha256(PNG).hexdigest()
    assert meta["sha256"] == hashlib.sha256(fitted_png).hexdigest()
    assert meta["created"]
    assert meta["source_record"] == {
        "prompt": "a tiny red dot", "provider": "gemini",
        "model": "gemini-2.5-flash-image", "alias": "nano-banana",
    }


def test_fit_source_record_none_without_source_sidecar(fit_calls, tmp_path):
    src = tmp_path / "bare.png"
    src.write_bytes(PNG)
    assert cli.main(["fit", str(src), "--size", "320x132"]) == 0
    meta = json.loads((tmp_path / "bare-fit.png.json").read_text())
    assert meta["source_record"] is None


def test_fit_malformed_source_sidecar_degrades_to_null(fit_calls, tmp_path):
    src = tmp_path / "broken.png"
    src.write_bytes(PNG)
    src.with_suffix(src.suffix + ".json").write_text("{not json")
    assert cli.main(["fit", str(src)]) == 0
    meta = json.loads((tmp_path / "broken-fit.png.json").read_text())
    assert meta["source_record"] is None


def test_fit_source_record_missing_keys_are_null(fit_calls, tmp_path):
    src = tmp_path / "partial.png"
    src.write_bytes(PNG)
    src.with_suffix(src.suffix + ".json").write_text(json.dumps({"prompt": "just a prompt"}))
    assert cli.main(["fit", str(src)]) == 0
    meta = json.loads((tmp_path / "partial-fit.png.json").read_text())
    assert meta["source_record"] == {
        "prompt": "just a prompt", "provider": None, "model": None, "alias": None,
    }


# --- fit of a fit keeps the generation record (issue #99) ---


@pytest.mark.parametrize("in_place", [True, False], ids=["in-place", "separate-files"])
def test_fit_of_fit_keeps_the_generation_record(fit_calls, monkeypatch, tmp_path, in_place):
    monkeypatch.setattr(cli.config, "gemini_key", lambda: "fake")
    monkeypatch.setattr(cli.gemini, "generate", lambda *a, **k: [PNG])
    src = tmp_path / "logo.png"
    assert cli.main(["gen", "tiny red dot", "-o", str(src)]) == 0
    gen_record = _sidecar(tmp_path, "logo.png")
    expected = {k: gen_record[k] for k in ("prompt", "provider", "model", "alias")}

    first = src if in_place else tmp_path / "sized.png"
    second = src if in_place else tmp_path / "packed.png"
    assert cli.main(["fit", str(src), "--size", "10x10", "-o", str(first)]) == 0
    first_record = _sidecar(tmp_path, first.name)
    assert cli.main(["fit", str(first), "--max-kb", "30", "-o", str(second)]) == 0
    second_record = _sidecar(tmp_path, second.name)

    assert second_record["source_record"] == expected
    # The other fields still describe the immediate source.
    assert second_record["source"] == str(first)
    assert second_record["source_sha256"] == first_record["sha256"]


def test_fit_three_chained_fits_match_one(fit_calls, tmp_path):
    src = tmp_path / "a.png"
    src.write_bytes(PNG)
    (tmp_path / "a.png.json").write_text(json.dumps({
        "prompt": "a tiny red dot", "provider": "gemini",
        "model": "gemini-2.5-flash-image", "alias": "nano-banana",
    }))
    chain = [src] + [tmp_path / f"fit{i}.png" for i in (1, 2, 3)]
    for source, dest in zip(chain, chain[1:]):
        assert cli.main(["fit", str(source), "-o", str(dest)]) == 0
    records = [_sidecar(tmp_path, p.name)["source_record"] for p in chain[1:]]
    assert records[0]["prompt"] == "a tiny red dot"
    assert records[2] == records[1] == records[0]


@pytest.mark.parametrize("nested", [
    {"source_record": None},
    {"source_record": "a tiny red dot"},
    {"source_record": ["a tiny red dot"]},
    {},
], ids=["null", "string", "list", "absent"])
def test_fit_of_fit_without_a_usable_source_record_writes_null(fit_calls, tmp_path, nested):
    src = tmp_path / "once.png"
    src.write_bytes(PNG)
    (tmp_path / "once.png.json").write_text(json.dumps({"operation": "fit", **nested}))
    assert cli.main(["fit", str(src)]) == 0
    assert _sidecar(tmp_path, "once-fit.png")["source_record"] is None


def test_fit_explicit_out_sidecar_next_to_dest(fit_calls, fitted_png, tmp_path):
    src = tmp_path / "in.png"
    src.write_bytes(PNG)
    out = tmp_path / "sub" / "dir" / "logo.png"
    out.parent.mkdir(parents=True)
    assert cli.main(["fit", str(src), "-o", str(out)]) == 0
    assert out.read_bytes() == fitted_png
    assert (tmp_path / "sub" / "dir" / "logo.png.json").is_file()


def test_fit_stdout_is_destination_path_only(fit_calls, tmp_path, capsys):
    src = tmp_path / "in.png"
    src.write_bytes(PNG)
    cli.main(["fit", str(src)])
    cap = capsys.readouterr()
    assert cap.out == str(tmp_path / "in-fit.png") + "\n"
    assert cap.err == ""


# --- fit in-place source_sha256 (issue #37) ---


def test_fit_in_place_source_sha256_is_prefit_bytes(fit_calls, fitted_png, tmp_path):
    """-o pointing at the source must record the PRE-fit source hash."""
    import hashlib

    src = tmp_path / "logo.png"
    src.write_bytes(PNG)
    src.with_suffix(src.suffix + ".json").write_text(json.dumps({
        "prompt": "a tiny red dot", "provider": "gemini",
        "model": "gemini-2.5-flash-image", "alias": "nano-banana",
    }))
    assert cli.main(["fit", str(src), "-o", str(src)]) == 0
    assert src.read_bytes() == fitted_png
    meta = json.loads((tmp_path / "logo.png.json").read_text())
    assert meta["source_sha256"] == hashlib.sha256(PNG).hexdigest()
    assert meta["source_sha256"] != hashlib.sha256(fitted_png).hexdigest()
    assert meta["sha256"] == hashlib.sha256(fitted_png).hexdigest()
    assert set(meta) == FIT_RECORD_KEYS
    assert meta["source_record"] == {
        "prompt": "a tiny red dot", "provider": "gemini",
        "model": "gemini-2.5-flash-image", "alias": "nano-banana",
    }


def test_fit_in_place_alias_spelling_records_prefit_hash(fit_calls, fitted_png, tmp_path):
    """-o given as sub/../<name>.png aliases the source; hash must not depend on path comparison."""
    import hashlib

    (tmp_path / "sub").mkdir()
    src = tmp_path / "logo.png"
    src.write_bytes(PNG)
    alias = tmp_path / "sub" / ".." / "logo.png"
    assert cli.main(["fit", str(src), "-o", str(alias)]) == 0
    assert src.read_bytes() == fitted_png
    meta = json.loads((tmp_path / "logo.png.json").read_text())
    assert meta["source_sha256"] == hashlib.sha256(PNG).hexdigest()
    assert meta["source_sha256"] != hashlib.sha256(fitted_png).hexdigest()
    assert meta["sha256"] == hashlib.sha256(fitted_png).hexdigest()


# --- one sidecar path rule and writer for gen, edit and fit (issue #69) ---


@pytest.mark.parametrize("image,sidecar", [
    ("a.png", "a.png.json"),
    ("a.JPG", "a.JPG.json"),
    ("noext", "noext.json"),
    ("archive.tar.gz", "archive.tar.gz.json"),
])
def test_sidecar_path_appends_json_to_the_whole_image_name(image, sidecar):
    assert cli._sidecar_path(Path(image)) == Path(sidecar)


def test_fit_reads_the_sidecar_gen_wrote_under_corrected_extension(
        fit_calls, monkeypatch, tmp_path, capsys):
    """`gen -o wanted.png` returning JPEG writes wanted.jpg(.json); fit must find it."""
    monkeypatch.setattr(cli.config, "gemini_key", lambda: "fake")
    monkeypatch.setattr(cli.gemini, "generate", lambda *a, **k: [JPEG])
    assert cli.main(["gen", "tiny red dot", "-o", str(tmp_path / "wanted.png")]) == 0
    jpg = tmp_path / "wanted.jpg"
    gen_record = json.loads((tmp_path / "wanted.jpg.json").read_text())
    assert jpg.read_bytes() == JPEG and gen_record["format"] == "jpeg"

    assert cli.main(["fit", str(jpg)]) == 0
    dest = tmp_path / "wanted-fit.png"
    fit_record = json.loads((tmp_path / "wanted-fit.png.json").read_text())
    assert fit_record["source"] == str(jpg)
    assert fit_record["source_record"] == {
        k: gen_record[k] for k in ("prompt", "provider", "model", "alias")
    }
    assert fit_record["source_record"]["prompt"] == "tiny red dot"
    assert capsys.readouterr().out.splitlines() == [str(jpg), str(dest)]
    for name in ("wanted.jpg.json", "wanted-fit.png.json"):
        text = (tmp_path / name).read_text()
        assert text == json.dumps(json.loads(text), indent=2) + "\n"


# --- fit streams file hashes (issue #70) ---


def test_fit_hashes_without_reading_whole_files(fit_calls, fitted_png, tmp_path, monkeypatch):
    """Source and destination digests must come from a streaming read, never Path.read_bytes."""
    import hashlib

    src = tmp_path / "big.png"
    data = PNG + bytes(range(256)) * 4096
    src.write_bytes(data)
    out = tmp_path / "out.png"

    def _no_whole_file_read(self):
        raise AssertionError(f"whole-file read of {self}")

    monkeypatch.setattr(Path, "read_bytes", _no_whole_file_read)
    assert cli.main(["fit", str(src), "-o", str(out)]) == 0
    meta = json.loads((tmp_path / "out.png.json").read_text())
    assert meta["source_sha256"] == hashlib.sha256(data).hexdigest()
    assert meta["sha256"] == hashlib.sha256(fitted_png).hexdigest()


# --- a corrected name never replaces a file (issue #96) ---

SOURCE = JPEG + b"the original photo"


@pytest.fixture
def edit(monkeypatch):
    """`edit` with a stubbed provider that returns JPEG bytes."""
    def _edit(image, out, *extra):
        monkeypatch.setattr(cli.config, "gemini_key", lambda: "fake")
        monkeypatch.setattr(cli.gemini, "generate", lambda *a, **k: [JPEG])
        return cli.main(["edit", str(image), "recolor", "-o", str(out), *extra])
    return _edit


def test_corrected_name_does_not_overwrite_the_source(edit, tmp_path, capsys):
    src = tmp_path / "photo.jpg"
    src.write_bytes(SOURCE)
    assert edit(src, tmp_path / "photo.png", "--json") == 0
    assert src.read_bytes() == SOURCE
    assert not (tmp_path / "photo.jpg.json").exists()
    real = tmp_path / "photo-1.jpg"
    assert real.read_bytes() == JPEG
    cap = capsys.readouterr()
    assert [r["path"] for r in json.loads(cap.out)] == [str(real)]
    assert f"wrote {real} ({src} is taken)" in cap.err
    assert _sidecar(tmp_path, "photo-1.jpg")["refs"] == [str(src)]


def test_corrected_name_leaves_unrelated_image_and_sidecar(run, tmp_path, capsys):
    logo, sidecar = tmp_path / "logo.jpg", tmp_path / "logo.jpg.json"
    logo.write_bytes(SOURCE)
    sidecar.write_text('{"prompt": "earlier"}')
    assert run(tmp_path / "logo.png", [JPEG]) == 0
    assert logo.read_bytes() == SOURCE
    assert sidecar.read_text() == '{"prompt": "earlier"}'
    assert capsys.readouterr().out == f"{tmp_path / 'logo-1.jpg'}\n"
    assert (tmp_path / "logo-1.jpg").read_bytes() == JPEG
    assert (tmp_path / "logo-1.jpg.json").is_file()


def test_free_name_has_neither_image_nor_sidecar(run, tmp_path):
    (tmp_path / "out.jpg.json").write_text("orphan 0")
    (tmp_path / "out-1.jpg").write_bytes(SOURCE)
    (tmp_path / "out-2.jpg.json").write_text("orphan 2")
    assert run(tmp_path / "out.png", [JPEG]) == 0
    assert (tmp_path / "out-3.jpg").read_bytes() == JPEG
    assert (tmp_path / "out.jpg.json").read_text() == "orphan 0"
    assert (tmp_path / "out-1.jpg").read_bytes() == SOURCE
    assert (tmp_path / "out-2.jpg.json").read_text() == "orphan 2"
    assert not (tmp_path / "out.jpg").exists()


def test_symlink_to_the_input_is_not_written_through(edit, tmp_path):
    src = tmp_path / "original.jpg"
    src.write_bytes(SOURCE)
    (tmp_path / "out.jpg").symlink_to(src)
    assert edit(src, tmp_path / "out.png") == 0
    assert src.read_bytes() == SOURCE
    assert (tmp_path / "out.jpg").is_symlink()
    assert (tmp_path / "out-1.jpg").read_bytes() == JPEG


@pytest.mark.parametrize("link", ["out.jpg", "out.jpg.json"])
def test_dangling_symlink_is_not_written_through(run, tmp_path, link):
    target = tmp_path / "elsewhere"
    (tmp_path / link).symlink_to(target)
    assert run(tmp_path / "out.png", [JPEG]) == 0
    assert not target.exists()
    assert (tmp_path / "out-1.jpg").read_bytes() == JPEG


def test_input_reached_through_a_directory_not_yet_made(edit, tmp_path):
    src = tmp_path / "photo.jpg"
    src.write_bytes(SOURCE)
    assert edit(src, tmp_path / "new" / ".." / "photo.png") == 0
    assert src.read_bytes() == SOURCE
    assert (tmp_path / "photo-1.jpg").read_bytes() == JPEG


def test_n_corrected_names_do_not_collide(tmp_path, capsys, monkeypatch):
    (tmp_path / "out-1.jpg").write_bytes(SOURCE)
    (tmp_path / "out-2.jpg").write_bytes(SOURCE)
    first, second = JPEG + b"1", JPEG + b"2"
    responses = iter([[first], [second]])
    monkeypatch.setattr(cli.config, "gemini_key", lambda: "fake")
    monkeypatch.setattr(cli.gemini, "generate", lambda *a, **k: next(responses))
    assert cli.main(_gen_argv(tmp_path / "out.png", n=2)) == 0
    assert capsys.readouterr().out.split() == [
        str(tmp_path / "out-1-1.jpg"), str(tmp_path / "out-2-1.jpg")
    ]
    assert (tmp_path / "out-1.jpg").read_bytes() == SOURCE
    assert (tmp_path / "out-2.jpg").read_bytes() == SOURCE
    assert (tmp_path / "out-1-1.jpg").read_bytes() == first
    assert (tmp_path / "out-2-1.jpg").read_bytes() == second


def test_repeated_run_keeps_both_results(run, tmp_path):
    run(tmp_path / "out.png", [JPEG + b"1"])
    run(tmp_path / "out.png", [JPEG + b"2"])
    assert (tmp_path / "out.jpg").read_bytes() == JPEG + b"1"
    assert (tmp_path / "out-1.jpg").read_bytes() == JPEG + b"2"


@pytest.mark.parametrize("name", ["a.jpg", "a.jpeg"])
def test_exact_name_still_overwrites(edit, tmp_path, capsys, name):
    """An in-place edit: the user typed the name and it needs no correction."""
    src = tmp_path / name
    src.write_bytes(SOURCE)
    src.with_name(name + ".json").write_text("old")
    assert edit(src, src) == 0
    assert src.read_bytes() == JPEG
    assert _sidecar(tmp_path, name)["format"] == "jpeg"
    cap = capsys.readouterr()
    assert cap.out == f"{src}\n"
    assert cap.err == ""
