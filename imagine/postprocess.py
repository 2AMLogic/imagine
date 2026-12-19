"""Post-processing: fit an image to a platform spec (exact size, byte budget).

Shells out to ImageMagick (`magick`). Kept out of the providers on purpose —
generation and packaging are separate concerns, and specs like "Google
Workspace logo: 320x132, under 30 KB" are pure packaging.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

_ALPHA_OK = {".png", ".webp", ".avif", ".tif", ".tiff"}


class UsageError(ValueError):
    """A command-line option given an invalid value (`--n`, `--size`, `--max-kb`).

    `cli.main` prints the message on stderr and exits 2; a direct caller of
    `fit` gets it as the ValueError it is.
    """


def pixel_size(size: str, forms: str = "WxH pixels, e.g. 320x132") -> tuple[int, int]:
    """Split a `--size WxH` geometry into (width, height); both must be >= 1.

    `forms` names the accepted spellings in the error for a value that is not
    WxH at all (`gen` / `edit` also take 1K/2K/4K).
    """
    match = re.fullmatch(r"(\d+)x(\d+)", size.lower())
    if not match:
        raise UsageError(f"--size must be {forms}, got '{size}'")
    width, height = int(match.group(1)), int(match.group(2))
    if width < 1 or height < 1:
        raise UsageError(f"--size dimensions must be >= 1, got '{size}'")
    return width, height


def validate_fit_options(size: str | None, max_kb: int | None) -> str | None:
    """Check fit options and return the ImageMagick geometry, if supplied."""
    geometry = None
    if size is not None:
        width, height = pixel_size(size)
        geometry = f"{width}x{height}"
    if max_kb is not None and max_kb < 1:
        raise UsageError(f"--max-kb must be >= 1, got {max_kb}")
    return geometry


def _run(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise SystemExit(f"imagine: {' '.join(cmd[:2])} failed: {proc.stderr.strip()[:500]}")


def fit(
    src: Path,
    dest: Path,
    size: str | None = None,
    max_kb: int | None = None,
    mode: str = "contain",
) -> Path:
    """Resize `src` to `size` (WxH) and/or compress under `max_kb`, into `dest`.

    mode "contain" letterboxes (onto transparency for .png/.webp/.avif/
    .tif/.tiff; white for the rest — including .gif, whose binary
    transparency would fringe on an anti-aliased resize — flattened with
    `-alpha remove` so any transparency the source carries composites
    against the background instead of being left to the destination
    encoder); "cover" center-crops.

    A `size` that is not WxH with both sides >= 1, or a `max_kb` below 1,
    raises UsageError before anything runs or is written — including the
    directory around `dest`, which is otherwise created when missing.
    """
    geometry = validate_fit_options(size, max_kb)

    if not shutil.which("magick"):
        raise SystemExit("imagine: `magick` (ImageMagick) is required for fit — brew install imagemagick")

    if max_kb is not None and dest.suffix.lower() != ".png":
        raise SystemExit(
            f"imagine: --max-kb needs a PNG destination (got "
            f"{dest.suffix or 'no extension'}) — the byte-budget pass re-encodes "
            f"as PNG8; drop --max-kb or pass a .png --out"
        )

    dest.parent.mkdir(parents=True, exist_ok=True)

    cmd = ["magick", str(src)]
    if geometry is not None:
        if mode == "cover":
            cmd += ["-resize", f"{geometry}^", "-gravity", "center", "-extent", geometry]
        else:
            bg = "none" if dest.suffix.lower() in _ALPHA_OK else "white"
            cmd += ["-background", bg, "-resize", geometry,
                    "-gravity", "center", "-extent", geometry]
            if bg == "white":
                cmd += ["-alpha", "remove"]
    cmd.append(str(dest))
    _run(cmd)

    if max_kb is not None:
        # Walk color depth down until the byte budget is met.
        for colors in (0, 255, 128, 64, 32):
            if dest.stat().st_size <= max_kb * 1024:
                return dest
            if colors:
                _run(["magick", str(dest), "-dither", "FloydSteinberg",
                      "-colors", str(colors), f"png8:{dest}"])
        if dest.stat().st_size > max_kb * 1024:
            raise SystemExit(
                f"imagine: could not get {dest.name} under {max_kb} KB "
                f"(currently {dest.stat().st_size // 1024} KB) — try a smaller --size"
            )
    return dest
