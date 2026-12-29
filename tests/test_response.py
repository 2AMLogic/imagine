"""Reply-reading helpers: excerpts, JSON and base64 decoding. No network."""

import http.client
import io
import urllib.error

import pytest

from imagine.providers import _response


def test_body_excerpt_folds_whitespace_and_cuts_with_an_ellipsis():
    body = ("  <html>\r\n\t<head>" + "x" * 1000 + "</head>\n</html>  ").encode()
    out = _response.body_excerpt(body)
    assert out == "<html> <head>" + "x" * 187 + "…"
    assert "\n" not in out and "\r" not in out


def test_body_excerpt_keeps_a_short_body_whole():
    assert _response.body_excerpt(b'{"error": "upstream"}') == '{"error": "upstream"}'


def test_body_excerpt_decodes_bad_bytes_instead_of_raising():
    assert _response.body_excerpt(b"\xff\xfe ok") == "\ufffd\ufffd ok"


def test_body_excerpt_marks_a_body_cut_before_its_end():
    assert _response.body_excerpt(b" " * 10_000 + b"x") == "…"


def test_describe_names_a_mute_http_exception():
    assert _response.describe(http.client.UnknownTransferEncoding()) == "UnknownTransferEncoding()"
    assert _response.describe(http.client.IncompleteRead(b"", 3)) == (
        "IncompleteRead(0 bytes read, 3 more expected)")


def test_describe_keeps_os_error_text_on_one_line():
    assert _response.describe(urllib.error.URLError("reset")) == "<urlopen error reset>"
    assert _response.describe(ConnectionResetError(104, "reset\nby peer")) == "[Errno 104] reset by peer"


def test_describe_cuts_a_long_status_line():
    out = _response.describe(http.client.BadStatusLine("x" * 5000))
    assert len(out) == 201 and out.endswith("…")
    assert out.startswith("BadStatusLine('" + "x" * 100)


def test_error_body_is_the_whole_body_when_it_arrives():
    err = urllib.error.HTTPError("u", 503, "err", {}, io.BytesIO(b"busy"))
    assert _response.error_body(err) == "busy"


def test_error_body_keeps_the_part_that_arrived_when_cut_off():
    class CutOff(io.BytesIO):
        def read(self, *args):
            raise http.client.IncompleteRead(b"part", 10)

    assert _response.error_body(urllib.error.HTTPError("u", 503, "err", {}, CutOff())) == "part"


def test_load_json_returns_an_object():
    assert _response.load_json(b'{"a": 1}', "application/json", provider="p", model_id="m") == {"a": 1}


@pytest.mark.parametrize("raw, what", [
    (b"<html>", "non-JSON"),
    (b"", "non-JSON"),
    (b"\xff\xfe", "non-JSON"),
    (b"null", "non-JSON"),
    (b"[]", "JSON that is not an object"),
    (b'"ok"', "JSON that is not an object"),
])
def test_load_json_rejects_anything_but_an_object(raw, what):
    with pytest.raises(SystemExit) as exc:
        _response.load_json(raw, "", provider="p", model_id="m")
    shown = raw.decode("utf-8", "replace")
    assert str(exc.value) == f"imagine: p returned {what} for m (content type none): {shown}"


def test_load_json_names_the_content_type():
    with pytest.raises(SystemExit, match=r"returned non-JSON for m \(content type text/html; charset=utf-8\): <html>"):
        _response.load_json(b"<html>", "text/html; charset=utf-8", provider="p", model_id="m")


@pytest.mark.parametrize("value, expected", [
    ("aGk=", b"hi"),
    ("data:image/png;base64,aGk=", b"hi"),
    ("data:image/png;base64, aG\nk=", b"hi"),
    ("aW1hZ2UtYnl0ZXM=", b"image-bytes"),
])
def test_decode_image_accepts_base64_and_data_uris(value, expected):
    assert _response.decode_image(value, provider="p", model_id="m") == expected


@pytest.mark.parametrize("value", [
    "not base64!", "@@@", "a", "-", "data:image/png;base64", "  ", "aGk==",
    "https://cdn.example/x.png", 123, None, {"url": "x"}, ["aGk="],
])
def test_decode_image_rejects_anything_else(value):
    with pytest.raises(SystemExit) as exc:
        _response.decode_image(value, provider="p", model_id="m")
    assert str(exc.value).startswith(
        "imagine: p returned image data that is not valid base64 for m: ")
    assert "\n" not in str(exc.value)
