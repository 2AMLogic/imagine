"""Gemini image generation (Nano Banana family) via generateContent."""

from __future__ import annotations

import base64
import http.client
import json
import mimetypes
import urllib.error
import urllib.request
from pathlib import Path

from ._response import (
    BadReply,
    decode_image,
    describe,
    error_body,
    load_json,
    parse_object,
    reply_excerpt,
)
from ._retry import fetch

API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

# Aspect ratios the imageConfig accepts; anything else is passed through
# with a warning from the CLI layer.
KNOWN_ASPECT_RATIOS = {
    "1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9",
}
KNOWN_IMAGE_SIZES = {"1K", "2K", "4K"}


def _inline_part(path: Path) -> dict:
    mime = mimetypes.guess_type(path.name)[0] or "image/png"
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    return {"inlineData": {"mimeType": mime, "data": data}}


def _build_request(model_id: str, api_key: str, body: dict) -> urllib.request.Request:
    return urllib.request.Request(
        API.format(model=model_id),
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )


def _request(model_id: str, api_key: str, body: dict, retry: bool = True) -> dict:
    req = _build_request(model_id, api_key, body)
    raw, content_type = fetch(req, 300, provider="gemini", model_id=model_id, retry=retry)
    return load_json(raw, content_type, req, provider="gemini", model_id=model_id)


def _extract_images(response: dict, model_id: str) -> list[bytes]:
    images: list[bytes] = []
    for candidate in response.get("candidates", []):
        for part in candidate.get("content", {}).get("parts", []):
            inline = part.get("inlineData") or part.get("inline_data")
            # A present but empty or null field is a bad image, not a missing one:
            # validate it here rather than pay for the fallback request.
            if inline and "data" in inline:
                images.append(decode_image(inline["data"], provider="gemini", model_id=model_id))
    return images


def generate(
    model_id: str,
    prompt: str,
    api_key: str,
    refs: list[Path] = [],
    aspect_ratio: str | None = None,
    image_size: str | None = None,
    retry: bool = True,
) -> list[bytes]:
    parts: list[dict] = [_inline_part(p) for p in refs]
    parts.append({"text": prompt})

    generation_config: dict = {"responseModalities": ["IMAGE"]}
    image_config: dict = {}
    if aspect_ratio:
        image_config["aspectRatio"] = aspect_ratio
    if image_size:
        image_config["imageSize"] = image_size
    if image_config:
        generation_config["imageConfig"] = image_config

    body = {
        "contents": [{"parts": parts}],
        "generationConfig": generation_config,
    }
    response = _request(model_id, api_key, body, retry)
    images = _extract_images(response, model_id)
    if not images:
        # Some model versions want TEXT alongside IMAGE; retry once.
        body["generationConfig"]["responseModalities"] = ["TEXT", "IMAGE"]
        response = _request(model_id, api_key, body, retry)
        images = _extract_images(response, model_id)
    if not images:
        feedback = response.get("promptFeedback") or response.get("candidates")
        raise SystemExit(
            f"imagine: gemini returned no image for {model_id}: "
            f"{reply_excerpt(json.dumps(feedback), _build_request(model_id, api_key, body), 2000)}"
        )
    return images


def check(api_key: str, model_id: str) -> str | None:
    """Cheap connectivity/entitlement check. Returns an error string or None."""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}"
    req = urllib.request.Request(url, headers={"x-goog-api-key": api_key})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw, content_type = resp.read(), resp.headers.get("Content-Type", "")
        parse_object(raw, content_type, req)
    except urllib.error.HTTPError as err:
        return f"HTTP {err.code}: {error_body(err, req, 300)}"
    except (OSError, http.client.HTTPException) as err:
        return describe(err, req)
    except BadReply as bad:
        return str(bad)
    return None
