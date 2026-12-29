"""Reading a provider's reply: its error text, its JSON, its image data."""

from __future__ import annotations

import base64
import http.client
import json
import urllib.error

EXCERPT_CHARS = 200


def _excerpt(text: str, limit: int = EXCERPT_CHARS, *, more: bool = False) -> str:
    """`text` on one line, cut to `limit` characters; … marks that more was cut."""
    flat = " ".join(text.split())
    return flat[:limit] + ("…" if more or len(flat) > limit else "")


def body_excerpt(raw: bytes, limit: int = EXCERPT_CHARS) -> str:
    """The start of a reply body on one line; only the head of a large body is decoded."""
    head = raw[: limit * 8]
    return _excerpt(head.decode("utf-8", "replace"), limit, more=len(raw) > len(head))


def describe(err: BaseException) -> str:
    """An exception as one short line. http.client's str() is a bare line or
    empty, so they are shown as repr(), which names them."""
    if isinstance(err, http.client.HTTPException):
        return _excerpt(repr(err))
    return _excerpt(str(err) or type(err).__name__)


def error_body(err: urllib.error.HTTPError) -> str:
    """An error reply's body; if the connection dropped during it, the part that arrived."""
    try:
        raw = err.read()
    except http.client.HTTPException as exc:
        raw = getattr(exc, "partial", b"")
    return raw.decode("utf-8", "replace")


def load_json(raw: bytes, content_type: str, *, provider: str, model_id: str) -> dict:
    """A 2xx reply as a JSON object, or SystemExit with one line saying what came instead.

    Not retried: a 2xx may already have been billed.
    """
    try:
        body = json.loads(raw)
    except ValueError:
        body = None
    if not isinstance(body, dict):
        what = "non-JSON" if body is None else "JSON that is not an object"
        raise SystemExit(
            f"imagine: {provider} returned {what} for {model_id} "
            f"(content type {content_type or 'none'}): {body_excerpt(raw)}"
        ) from None
    return body


def decode_image(value: object, *, provider: str, model_id: str) -> bytes:
    """Base64 image data (or a data URI holding it), or SystemExit with one line."""
    if isinstance(value, str) and value.startswith("data:"):
        value = value.partition(",")[2]
    try:
        data = base64.b64decode("".join(value.split()), validate=True)
        if not data:
            raise ValueError("it decodes to no bytes")
    except (AttributeError, TypeError, ValueError) as err:
        raise SystemExit(
            f"imagine: {provider} returned image data that is not valid base64 "
            f"for {model_id}: {err}"
        ) from None
    return data
