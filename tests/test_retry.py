import email.message
import http.client
import io
import json
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from imagine import cli
from imagine.providers import _retry, gemini

FIXTURE = (Path(__file__).parent / "fixtures" / "gemini_503_unavailable.json").read_bytes()
OK = json.dumps({"candidates": [{"content": {"parts": [
    {"inlineData": {"mimeType": "image/png", "data": "aGk="}}]}}]}).encode()
HTML = (b"<html>\r\n  <head><title>502 Bad Gateway</title></head>\n"
        b"  <body><center>nginx</center></body>\r\n</html>\n")
HTML_ON_ONE_LINE = ("<html> <head><title>502 Bad Gateway</title></head> "
                    "<body><center>nginx</center></body> </html>")


class FakeResp(io.BytesIO):
    headers = {"Content-Type": "application/json"}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def http_error(code, body=FIXTURE, retry_after=None):
    hdrs = email.message.Message()
    if retry_after is not None:
        hdrs["Retry-After"] = str(retry_after)
    return urllib.error.HTTPError("http://x", code, "err", hdrs, io.BytesIO(body))


def cut_off_error(code=503):
    """An HTTPError whose body drops partway through being read."""
    class CutOff(io.BytesIO):
        def read(self, *args):
            raise http.client.IncompleteRead(b'{"error": "overloaded', 50)

    return urllib.error.HTTPError("http://x", code, "err", email.message.Message(), CutOff())


def html_resp():
    resp = FakeResp(HTML)
    resp.headers = {"Content-Type": "text/html; charset=utf-8"}
    return resp


@pytest.fixture
def script(monkeypatch):
    """Install a scripted urlopen; returns (calls, sleeps)."""
    calls, sleeps = [], []

    def install(*outcomes):
        seq = list(outcomes)

        def fake(req, timeout=None):
            calls.append(req)
            out = seq.pop(0)
            if isinstance(out, BaseException):
                raise out
            return out if hasattr(out, "read") else FakeResp(out)

        monkeypatch.setattr(urllib.request, "urlopen", fake)
        return calls, sleeps

    monkeypatch.setattr(_retry, "_sleep", sleeps.append)
    monkeypatch.setattr(_retry, "_jitter", lambda: 0)
    monkeypatch.delenv("IMAGINE_NO_RETRY", raising=False)
    return install


class _RawReply(BaseHTTPRequestHandler):
    """Answers every POST with fixed bytes, well-formed or not, then closes."""
    REPLY = b""
    hits = 0

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        type(self).hits += 1
        self.wfile.write(self.REPLY)
        self.wfile.flush()
        self.close_connection = True

    def log_message(self, *args):
        pass


@pytest.fixture
def local_server(monkeypatch):
    """Start local servers answering each POST with bytes of the caller's choice."""
    servers = []
    monkeypatch.setattr(urllib.request, "_opener",
                        urllib.request.build_opener(urllib.request.ProxyHandler({})))
    monkeypatch.setattr(_retry, "_sleep", lambda _delay: None)
    monkeypatch.setattr(_retry, "_jitter", lambda: 0)
    monkeypatch.delenv("IMAGINE_NO_RETRY", raising=False)

    def start(reply: bytes):
        handler = type("Handler", (_RawReply,), {"REPLY": reply})
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05},
                         daemon=True).start()
        servers.append(server)
        monkeypatch.setattr(gemini, "API", f"http://127.0.0.1:{server.server_address[1]}/{{model}}")
        return handler

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def run(retry=True):
    return gemini._request("m", "k", {}, retry)


def test_503_then_success(script, capsys):
    calls, sleeps = script(http_error(503), OK)
    assert run()["candidates"]
    assert len(calls) == 2 and sleeps == [1.0]
    out = capsys.readouterr()
    assert out.out == ""
    assert "gemini 503, retrying in 1s (attempt 2/3)" in out.err


def test_503_exhausted_raises_original_message(script):
    calls, sleeps = script(http_error(503), http_error(503), http_error(503))
    with pytest.raises(SystemExit) as exc:
        run()
    assert str(exc.value).startswith("imagine: gemini 503 for m: ")
    assert "UNAVAILABLE" in str(exc.value)
    assert len(calls) == 3 and sleeps == [1.0, 2.0]


def test_429_honours_retry_after(script):
    calls, sleeps = script(http_error(429, retry_after=2), OK)
    run()
    assert sleeps == [2.0]


def test_retry_after_over_cap_fails_without_sleep(script):
    calls, sleeps = script(http_error(429, retry_after=120))
    with pytest.raises(SystemExit, match="gemini 429 for m"):
        run()
    assert len(calls) == 1 and sleeps == []


@pytest.mark.parametrize("code", [400, 401, 403, 404])
def test_non_transient_fails_fast(script, code):
    calls, sleeps = script(http_error(code))
    with pytest.raises(SystemExit, match=f"gemini {code} for m"):
        run()
    assert len(calls) == 1 and sleeps == []


def test_urlerror_then_success(script):
    calls, sleeps = script(urllib.error.URLError("reset"), OK)
    run()
    assert len(calls) == 2


def test_connection_error_exhausted_is_clean_exit(script):
    script(ConnectionResetError("x"), TimeoutError("y"), urllib.error.URLError("z"))
    with pytest.raises(SystemExit, match="connection error"):
        run()


def test_cut_off_body_while_reading_is_retried(script, capsys):
    class CutOff(FakeResp):
        def read(self, *args):
            raise http.client.IncompleteRead(OK[:10], len(OK) - 10)

    calls, sleeps = script(CutOff(), OK)
    assert run()["candidates"]
    assert len(calls) == 2 and sleeps == [1.0]
    assert "gemini connection error, retrying in 1s (attempt 2/3)" in capsys.readouterr().err


@pytest.mark.parametrize("err, detail", [
    (http.client.IncompleteRead(b"x", 5), "IncompleteRead(1 bytes read, 5 more expected)"),
    (http.client.BadStatusLine("<html>\r\n"), "BadStatusLine('<html>\\r\\n')"),
    (http.client.UnknownTransferEncoding("chunky"), "UnknownTransferEncoding('chunky')"),
    (http.client.RemoteDisconnected("Remote end closed connection without response"),
     "RemoteDisconnected('Remote end closed connection without response')"),
])
def test_http_exception_exhausted_is_connection_error(script, err, detail):
    calls, sleeps = script(err, err, err)
    with pytest.raises(SystemExit) as exc:
        run()
    assert str(exc.value) == f"imagine: gemini connection error for m: {detail}"
    assert "\n" not in str(exc.value) and "\r" not in str(exc.value)
    assert len(calls) == 3 and sleeps == [1.0, 2.0]


def test_bad_status_line_while_sending_is_retried(script, capsys):
    calls, sleeps = script(http.client.BadStatusLine("junk\r\n"), OK)
    assert run()["candidates"]
    assert len(calls) == 2 and sleeps == [1.0]
    assert "gemini connection error, retrying in 1s (attempt 2/3)" in capsys.readouterr().err


@pytest.mark.parametrize("how", ["flag", "env"])
def test_http_exception_honours_no_retry(script, monkeypatch, how):
    calls, sleeps = script(http.client.IncompleteRead(b"x", 5))
    if how == "env":
        monkeypatch.setenv("IMAGINE_NO_RETRY", "1")
    with pytest.raises(SystemExit, match="connection error for m: IncompleteRead"):
        run(retry=how != "flag")
    assert len(calls) == 1 and sleeps == []


def test_cut_off_error_body_keeps_what_arrived(script):
    calls, sleeps = script(cut_off_error(), cut_off_error(), cut_off_error())
    with pytest.raises(SystemExit) as exc:
        run()
    assert str(exc.value) == 'imagine: gemini 503 for m: {"error": "overloaded'
    assert len(calls) == 3 and sleeps == [1.0, 2.0]


def test_cut_off_body_from_local_server_is_connection_error(local_server, capsys):
    handler = local_server(b"HTTP/1.0 200 OK\r\nContent-Type: application/json\r\n"
                           b"Content-Length: 1000\r\n\r\n" + OK[:20])
    with pytest.raises(SystemExit) as exc:
        run()
    assert str(exc.value) == ("imagine: gemini connection error for m: "
                              "IncompleteRead(20 bytes read, 980 more expected)")
    assert handler.hits == 3
    err = capsys.readouterr().err
    assert "gemini connection error, retrying in 1s (attempt 2/3)" in err
    assert "gemini connection error, retrying in 2s (attempt 3/3)" in err


def test_bad_status_line_from_local_server_is_connection_error(local_server):
    handler = local_server(b"<!DOCTYPE html>\r\n<html><body>502</body></html>\r\n")
    with pytest.raises(SystemExit) as exc:
        run()
    assert str(exc.value) == ("imagine: gemini connection error for m: "
                              "BadStatusLine('<!DOCTYPE html>\\r\\n')")
    assert handler.hits == 3


def test_html_reply_is_one_line_error_and_not_retried(script):
    calls, sleeps = script(html_resp())
    with pytest.raises(SystemExit) as exc:
        gemini._request("gemini-3.1-flash-image", "SECRET_KEY", {})
    msg = str(exc.value)
    assert msg == ("imagine: gemini returned non-JSON for gemini-3.1-flash-image "
                   f"(content type text/html; charset=utf-8): {HTML_ON_ONE_LINE}")
    assert len(calls) == 1 and sleeps == []
    assert "SECRET_KEY" not in msg


def test_json_that_is_not_an_object_is_one_line_error(script):
    calls, _ = script(b"[]")
    with pytest.raises(SystemExit) as exc:
        gemini._request("gemini-3.1-flash-image", "SECRET_KEY", {})
    assert str(exc.value) == ("imagine: gemini returned JSON that is not an object for "
                              "gemini-3.1-flash-image (content type application/json): []")
    assert len(calls) == 1


def test_bad_base64_image_is_one_line_error(script):
    body = json.dumps({"candidates": [{"content": {"parts": [
        {"inlineData": {"mimeType": "image/png", "data": "not base64!"}}]}}]}).encode()
    calls, _ = script(body)
    with pytest.raises(SystemExit) as exc:
        gemini.generate("gemini-3.1-flash-image", "p", "SECRET_KEY")
    msg = str(exc.value)
    assert msg.startswith("imagine: gemini returned image data that is not valid base64 "
                          "for gemini-3.1-flash-image: ")
    assert len(calls) == 1 and "SECRET_KEY" not in msg and "\n" not in msg


def test_check_reports_bad_status_line_instead_of_raising(monkeypatch):
    def fake(req, timeout=None):
        raise http.client.BadStatusLine("junk\r\n")

    monkeypatch.setattr(urllib.request, "urlopen", fake)
    assert gemini.check("k", "m") == "BadStatusLine('junk\\r\\n')"


def test_retry_false_single_attempt(script):
    calls, sleeps = script(http_error(503))
    with pytest.raises(SystemExit, match="gemini 503"):
        run(retry=False)
    assert len(calls) == 1 and sleeps == []


def test_env_disables_retry(script, monkeypatch):
    monkeypatch.setenv("IMAGINE_NO_RETRY", "1")
    calls, _ = script(http_error(503))
    with pytest.raises(SystemExit):
        run()
    assert len(calls) == 1


def test_cli_no_retry_flag_parsed():
    import argparse
    p = argparse.ArgumentParser()
    cli._add_generation_options(p)
    assert p.parse_args(["--no-retry"]).no_retry is True
    assert p.parse_args([]).no_retry is False


KEY = "SYNTHETIC_KEY_0123456789"
ECHO = f"<html>x-goog-api-key: {KEY}</html>".encode()


@pytest.mark.parametrize("outcomes", [
    [FakeResp(ECHO)],
    [http.client.BadStatusLine(f"x-goog-api-key: {KEY}")] * 3,
    [urllib.error.HTTPError("u", 401, "no", {}, io.BytesIO(ECHO))],
    [json.dumps({"promptFeedback": KEY}).encode()] * 2,
])
def test_echoed_key_is_redacted(script, capsys, outcomes):
    script(*outcomes)
    with pytest.raises(SystemExit) as exc:
        gemini.generate("m", "p", KEY)
    assert "[redacted]" in str(exc.value)
    assert KEY not in str(exc.value) + capsys.readouterr().err


@pytest.mark.parametrize("data", ["", None])
def test_empty_image_data_fails_without_second_request(script, data):
    body = json.dumps({"candidates": [{"content": {"parts": [
        {"inlineData": {"mimeType": "image/png", "data": data}}]}}]}).encode()
    calls, _ = script(body)
    with pytest.raises(SystemExit, match="not valid base64"):
        gemini.generate("m", "p", KEY, retry=False)
    assert len(calls) == 1


def test_timeout_reading_error_body_keeps_status_and_retries(script):
    class Stalled(io.BytesIO):
        def read(self, *args):
            raise TimeoutError

    calls, _ = script(*(urllib.error.HTTPError("u", 503, "busy", {}, Stalled())
                        for _ in range(3)))
    with pytest.raises(SystemExit) as exc:
        run()
    assert str(exc.value) == "imagine: gemini 503 for m: (error body unavailable: TimeoutError)"
    assert len(calls) == 3


@pytest.mark.parametrize("reply, what", [
    (b"<html></html>", "non-JSON"), (b"[]", "JSON that is not an object")])
def test_check_rejects_unusable_success(script, reply, what):
    script(reply)
    assert gemini.check(KEY, "m").startswith(f"{what} reply ")


def test_check_accepts_model_object(script):
    script(b'{"name": "models/m"}')
    assert gemini.check(KEY, "m") is None
