import hashlib
import json
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from imagine import cli

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 8
WEBP = b"RIFF\x04\x00\x00\x00WEBPVP8 "
JUNK = b"not an image"


def _gen_argv(out, *, n=None, param=None, json_out=False, ar=None):
    """`gen` command line naming only the options a case sets; the rest are parser defaults."""
    argv = ["gen"]
    if out is not None:
        argv += ["--out", str(out)]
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
        """`batches` is what every call returns, or a `generate` double called once per call."""
        monkeypatch.setattr(cli.config, "gemini_key", lambda: "fake")
        generate = batches if callable(batches) else (lambda *a, **k: list(batches))
        monkeypatch.setattr(cli.gemini, "generate", generate)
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


# --- partial results when a later --n call fails (issue #97) -------------------

QUOTA_ERROR = "imagine: gemini 429 for gemini-2.5-flash-image: quota exceeded"


def _png(index):
    """PNG bytes that differ per index, so a file can be traced to the call that returned it."""
    return PNG[:-1] + bytes([index])


def _quota_error():
    """The error `fetch` raises for a final 429: a SystemExit carrying the message."""
    return SystemExit(QUOTA_ERROR)


def _per_call(*replies):
    """A `gemini.generate` double: call i answers with replies[i], an image list, or raises it."""
    pending = iter(replies)

    def _generate(*a, **k):
        reply = next(pending)
        if isinstance(reply, BaseException):
            raise reply
        return reply

    return _generate


def _written(*images):
    """The sidecar that goes with each image, sorted with it: the complete content of a directory."""
    return sorted(f"{image}{suffix}" for image in images for suffix in ("", ".json"))


def test_later_call_failure_keeps_the_images_already_written(run, tmp_path, capsys):
    """--n 4, call 3 fails: calls 1 and 2 are on disk with sidecars and on stdout; the run fails."""
    with pytest.raises(SystemExit) as excinfo:
        run(tmp_path / "out.png", _per_call([_png(1)], [_png(2)], _quota_error()), n=4)
    cap = capsys.readouterr()
    assert str(excinfo.value) == QUOTA_ERROR
    assert cap.out.split() == [str(tmp_path / "out-1.png"), str(tmp_path / "out-2.png")]
    assert sorted(p.name for p in tmp_path.iterdir()) == _written("out-1.png", "out-2.png")
    for index in (1, 2):
        image = tmp_path / f"out-{index}.png"
        assert image.read_bytes() == _png(index)
        assert _sidecar(tmp_path, f"out-{index}.png")["sha256"] == hashlib.sha256(_png(index)).hexdigest()
    assert cap.err == "imagine: 2 of 4 images written\n"


def test_later_call_failure_json_stdout_is_one_array_of_the_written_records(run, tmp_path, capsys):
    with pytest.raises(SystemExit):
        run(tmp_path / "out.png", _per_call([_png(1)], [_png(2)], _quota_error()), n=4, json_out=True)
    cap = capsys.readouterr()
    records = json.loads(cap.out)
    assert [r["path"] for r in records] == [str(tmp_path / "out-1.png"), str(tmp_path / "out-2.png")]
    assert set(records[0]) == BASE_RECORD_KEYS | {"params", "path"}
    assert cap.err == "imagine: 2 of 4 images written\n"


@pytest.mark.parametrize("json_out", [False, True])
def test_first_call_failure_writes_nothing_and_is_unchanged(run, tmp_path, capsys, json_out):
    with pytest.raises(SystemExit) as excinfo:
        run(tmp_path / "out.png", _per_call(_quota_error()), n=4, json_out=json_out)
    cap = capsys.readouterr()
    assert str(excinfo.value) == QUOTA_ERROR
    assert cap.out == "" and cap.err == ""
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("json_out", [False, True])
def test_successful_n_run_keeps_today_output(run, tmp_path, capsys, json_out):
    """Negative control: --n 3 succeeding names, records and streams exactly as before."""
    paths = [str(tmp_path / f"out-{i}.png") for i in (1, 2, 3)]
    assert run(tmp_path / "out.png", _per_call([_png(1)], [_png(2)], [_png(3)]), n=3, json_out=json_out) == 0
    cap = capsys.readouterr()
    reported = [r["path"] for r in json.loads(cap.out)] if json_out else cap.out.split()
    assert reported == paths
    assert cap.err == ""
    assert sorted(p.name for p in tmp_path.iterdir()) == _written("out-1.png", "out-2.png", "out-3.png")
    for index in (1, 2, 3):
        assert (tmp_path / f"out-{index}.png").read_bytes() == _png(index)


@pytest.mark.parametrize("n, expected", [
    (1, ["out-1.png", "out-2.png"]),
    (2, ["out-1.png", "out-2.png", "out-3.png", "out-4.png"]),
])
def test_calls_returning_two_images_get_distinct_names(run, tmp_path, capsys, n, expected):
    assert run(tmp_path / "out.png", _per_call([_png(1), _png(2)], [_png(3), _png(4)]), n=n) == 0
    assert capsys.readouterr().out.split() == [str(tmp_path / name) for name in expected]
    assert sorted(p.name for p in tmp_path.iterdir()) == _written(*expected)


def test_written_count_is_images_not_calls(run, tmp_path, capsys):
    """One call returning two images counts as two written when the next call fails."""
    with pytest.raises(SystemExit):
        run(tmp_path / "out.png", _per_call([_png(1), _png(2)], _quota_error()), n=2)
    assert capsys.readouterr().err == "imagine: 2 of 2 images written\n"


def test_default_names_for_n_run_share_one_stamp_and_number_from_one(run, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert run(None, _per_call([_png(1)], [_png(2)]), n=2) == 0
    written = [Path(line) for line in capsys.readouterr().out.split()]
    assert [re.sub(r"\d{8}-\d{6}", "STAMP", str(path)) for path in written] == [
        "tiny-red-dot-STAMP-1.png", "tiny-red-dot-STAMP-2.png",
    ]
    assert len({path.name.rsplit("-", 1)[0] for path in written}) == 1
    for path in written:
        assert path.read_bytes() == _png(int(path.stem.rsplit("-", 1)[1]))


def test_later_call_error_that_is_not_a_systemexit_keeps_the_images_too(run, tmp_path, capsys):
    """A malformed response raises a plain exception; files and stdout stay complete, the error still propagates."""
    with pytest.raises(ValueError, match="bad base64"):
        run(tmp_path / "out.png", _per_call([_png(1)], [_png(2)], ValueError("bad base64")), n=3, json_out=True)
    cap = capsys.readouterr()
    assert [r["path"] for r in json.loads(cap.out)] == [str(tmp_path / "out-1.png"), str(tmp_path / "out-2.png")]
    assert cap.err == "imagine: 2 of 3 images written\n"
    assert sorted(p.name for p in tmp_path.iterdir()) == _written("out-1.png", "out-2.png")


def test_edit_keeps_the_image_when_the_later_call_fails(tmp_path, capsys, monkeypatch):
    """`edit` routes through _generate, so a partial batch is kept there too."""
    (tmp_path / "in.png").write_bytes(PNG)
    monkeypatch.setattr(cli.config, "gemini_key", lambda: "fake")
    monkeypatch.setattr(cli.gemini, "generate", _per_call([_png(1)], _quota_error()))
    with pytest.raises(SystemExit):
        cli.main(["edit", str(tmp_path / "in.png"), "brighten",
                  "--out", str(tmp_path / "out.png"), "--n", "2"])
    cap = capsys.readouterr()
    assert cap.out == f"{tmp_path / 'out-1.png'}\n"
    assert cap.err == "imagine: 1 of 2 images written\n"
    assert _sidecar(tmp_path, "out-1.png")["prompt"] == "brighten"


def _gen_in_child(tmp_path, fail_at, *options):
    """`gen --n 4` in a fresh interpreter, with `gemini.generate` failing on call `fail_at`."""
    script = textwrap.dedent(f"""\
        import sys
        from imagine import cli
        PNG = b"\\x89PNG\\r\\n\\x1a\\n" + b"\\x00" * 8
        calls = 0

        def generate(*a, **k):
            global calls
            calls += 1
            if calls == {fail_at}:
                raise SystemExit({QUOTA_ERROR!r})
            return [PNG[:-1] + bytes([calls])]

        cli.config.gemini_key = lambda: "fake"
        cli.gemini.generate = generate
        raise SystemExit(cli.main(sys.argv[1:]))
        """)
    argv = ["gen", "tiny red dot", "--out", "out.png", "--n", "4", *options]
    return subprocess.run([sys.executable, "-c", script, *argv], cwd=tmp_path,
                          capture_output=True, text=True, check=False)


def test_gen_process_reports_the_written_count_then_the_error_and_exits_nonzero(tmp_path):
    """What a shell sees: the interpreter prints the SystemExit message after the summary."""
    proc = _gen_in_child(tmp_path, 3)
    assert proc.returncode == 1
    assert proc.stdout.split() == ["out-1.png", "out-2.png"]
    assert proc.stderr.splitlines() == ["imagine: 2 of 4 images written", QUOTA_ERROR]
    assert sorted(p.name for p in tmp_path.iterdir()) == _written("out-1.png", "out-2.png")


def test_gen_process_json_partial_run_prints_one_array(tmp_path):
    proc = _gen_in_child(tmp_path, 3, "--json")
    assert proc.returncode == 1
    assert [r["path"] for r in json.loads(proc.stdout)] == ["out-1.png", "out-2.png"]
    assert proc.stderr.splitlines() == ["imagine: 2 of 4 images written", QUOTA_ERROR]


def test_gen_process_first_call_failure_keeps_todays_streams_and_exit(tmp_path):
    proc = _gen_in_child(tmp_path, 1)
    assert proc.returncode == 1
    assert proc.stdout == ""
    assert proc.stderr == QUOTA_ERROR + "\n"
    assert list(tmp_path.iterdir()) == []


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
