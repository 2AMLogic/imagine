"""Reply-reading helpers: excerpts, JSON and base64 decoding. No network."""

import http.client
import io
import urllib.error
import urllib.request

import pytest

from imagine.providers import _response


KEY = "sk-synthetic-0123456789"
REQ = urllib.request.Request("http://x", headers={"Authorization": f"Bearer {KEY}"})


def _http_error(body):
    return urllib.error.HTTPError("u", 503, "err", {}, body)


def _failing_body(exc):
    class Failing(io.BytesIO):
        def read(self, *args):
            raise exc

    return _http_error(Failing())


def test_reply_excerpt_folds_whitespace_and_cuts_with_an_ellipsis():
    body = "  <html>\r\n\t<head>" + "x" * 1000 + "</head>\n</html>  "
    assert _response.reply_excerpt(body, REQ) == "<html> <head>" + "x" * 187 + "…"


@pytest.mark.parametrize("headers", [
    {"Authorization": f"Bearer {KEY}"}, {"x-goog-api-key": KEY},
])
def test_reply_excerpt_redacts_before_cutting(headers):
    req = urllib.request.Request("http://x", headers=headers)
    out = _response.reply_excerpt("x" * 190 + KEY + " tail", req)
    assert "sk-" not in out
    assert out.startswith("x" * 190 + "[redacted]")


def test_describe_names_a_mute_http_exception():
    assert _response.describe(http.client.UnknownTransferEncoding(), REQ) == "UnknownTransferEncoding()"
    assert _response.describe(http.client.IncompleteRead(b"", 3), REQ) == (
        "IncompleteRead(0 bytes read, 3 more expected)")


def test_describe_keeps_os_error_text_on_one_line():
    assert _response.describe(urllib.error.URLError("reset"), REQ) == "<urlopen error reset>"
    assert _response.describe(ConnectionResetError(104, "reset\nby peer"), REQ) == "[Errno 104] reset by peer"


def test_describe_cuts_and_redacts_a_long_status_line():
    out = _response.describe(http.client.BadStatusLine(KEY + "x" * 5000), REQ)
    assert len(out) == 201 and out.endswith("…")
    assert out.startswith("BadStatusLine('[redacted]xxx")


def test_error_body_is_redacted_and_on_one_line():
    err = _http_error(io.BytesIO(f"busy\nBearer {KEY}".encode()))
    assert _response.error_body(err, REQ) == "busy Bearer [redacted]"


def test_error_body_keeps_the_part_that_arrived_when_cut_off():
    err = _failing_body(http.client.IncompleteRead(b"part", 10))
    assert _response.error_body(err, REQ) == "part"


def test_error_body_redacts_a_credential_cut_off_midway():
    err = _failing_body(http.client.IncompleteRead(f"saw {KEY[:12]}".encode(), 10))
    assert _response.error_body(err, REQ) == "saw [redacted]"


@pytest.mark.parametrize("exc", [TimeoutError(), ConnectionResetError()])
def test_error_body_notes_a_body_that_cannot_be_read(exc):
    assert _response.error_body(_failing_body(exc), REQ) == (
        f"(error body unavailable: {type(exc).__name__})")


def test_load_json_returns_an_object():
    assert _response.load_json(b'{"a": 1}', "application/json", REQ, provider="p", model_id="m") == {"a": 1}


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
        _response.load_json(raw, "", REQ, provider="p", model_id="m")
    shown = raw.decode("utf-8", "replace")
    assert str(exc.value) == f"imagine: p returned {what} for m (content type none): {shown}"


def test_load_json_names_the_content_type():
    with pytest.raises(SystemExit, match=r"returned non-JSON for m \(content type text/html; charset=utf-8\): <html>"):
        _response.load_json(b"<html>", "text/html;\r\n charset=utf-8", REQ, provider="p", model_id="m")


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


def test_load_json_redacts_the_body_and_content_type():
    with pytest.raises(SystemExit) as exc:
        _response.load_json(f"saw {KEY}".encode(), f"text/plain; k={KEY}", REQ,
                            provider="p", model_id="m")
    assert str(exc.value) == (
        "imagine: p returned non-JSON for m (content type text/plain; k=[redacted]): saw [redacted]")
