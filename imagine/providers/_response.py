"""Reading a provider's reply: its error text, its JSON, its image data.

A reply can echo the request back (a proxy's diagnostic page), so reply text is
redacted against the request's credentials before it is cut or shown.
"""

from __future__ import annotations

import base64
import http.client
import json
import urllib.error
import urllib.request

EXCERPT_CHARS = 200
ERROR_BODY_CHARS = 2000
SECRET_HEADERS = {"authorization", "x-goog-api-key"}
REDACTED = "[redacted]"
# Real keys and tokens are far longer; blanking a shorter value would garble text.
MIN_SECRET_CHARS = 8


def _secrets(req: urllib.request.Request) -> list[str]:
    values = (v for k, v in req.header_items() if k.lower() in SECRET_HEADERS)
    stripped = (v.removeprefix("Bearer ").strip() for v in values)
    return [s for s in stripped if len(s) >= MIN_SECRET_CHARS]


def redact(text: str, req: urllib.request.Request) -> str:
    """`text` with the credentials `req` carries blanked out."""
    for secret in _secrets(req):
        text = text.replace(secret, REDACTED)
    return text


def _excerpt(text: str, limit: int = EXCERPT_CHARS) -> str:
    """`text` on one line, cut to `limit` characters; … marks that more was cut."""
    flat = " ".join(text.split())
    return flat[:limit] + ("…" if len(flat) > limit else "")


def reply_excerpt(text: str, req: urllib.request.Request, limit: int = EXCERPT_CHARS) -> str:
    """Reply text, redacted and then cut to one line."""
    return _excerpt(redact(text, req), limit)


def describe(err: BaseException, req: urllib.request.Request) -> str:
    """An exception as one short line. http.client's str() is a bare line or
    empty, so they are shown as repr(), which names them."""
    if isinstance(err, http.client.HTTPException):
        return reply_excerpt(repr(err), req)
    return reply_excerpt(str(err) or type(err).__name__, req)


def error_body(
    err: urllib.error.HTTPError, req: urllib.request.Request, limit: int = ERROR_BODY_CHARS
) -> str:
    """An error reply's body on one line. If reading it fails, the part that
    arrived, or else a note; the caller still has the status code."""
    try:
        return reply_excerpt(err.read().decode("utf-8", "replace"), req, limit)
    except (OSError, http.client.HTTPException) as exc:
        text = redact(getattr(exc, "partial", b"").decode("utf-8", "replace"), req)
        # The cut may fall inside an echoed credential.
        for secret in _secrets(req):
            for n in range(len(secret) - 1, 3, -1):
                if text.endswith(secret[:n]):
                    text = text[:-n] + REDACTED
                    break
        return _excerpt(text, limit) or f"(error body unavailable: {type(exc).__name__})"


class BadReply(ValueError):
    """A successful reply that is not a JSON object."""

    def __init__(self, what: str, detail: str) -> None:
        super().__init__(f"{what} reply {detail}")
        self.what = what
        self.detail = detail


def parse_object(raw: bytes, content_type: str, req: urllib.request.Request) -> dict:
    """A reply body as a JSON object, or BadReply."""
    try:
        body = json.loads(raw)
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise BadReply(
            "non-JSON" if body is None else "JSON that is not an object",
            f"(content type {reply_excerpt(content_type, req) or 'none'}): "
            f"{reply_excerpt(raw.decode('utf-8', 'replace'), req)}",
        )
    return body


def load_json(
    raw: bytes, content_type: str, req: urllib.request.Request, *, provider: str, model_id: str
) -> dict:
    """A 2xx reply as a JSON object, or SystemExit with one line saying what came instead.

    Not retried: a 2xx may already have been billed.
    """
    try:
        return parse_object(raw, content_type, req)
    except BadReply as bad:
        raise SystemExit(
            f"imagine: {provider} returned {bad.what} for {model_id} {bad.detail}"
        ) from None


def decode_image(value: object, *, provider: str, model_id: str) -> bytes:
    """Base64 image data (or a data URI holding it), or SystemExit with one line."""
    if isinstance(value, str) and value.startswith("data:"):
        value = value.partition(",")[2]
    try:
        if not isinstance(value, str):
            raise TypeError(f"it is {type(value).__name__}, not a string")
        data = base64.b64decode("".join(value.split()), validate=True)
        if not data:
            raise ValueError("it decodes to no bytes")
    except (TypeError, ValueError) as err:
        raise SystemExit(
            f"imagine: {provider} returned image data that is not valid base64 "
            f"for {model_id}: {err}"
        ) from None
    return data
