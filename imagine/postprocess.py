"""Post-processing: fit an image to a platform spec (exact size, byte budget).

Shells out to ImageMagick (`magick`). Kept out of the providers on purpose —
generation and packaging are separate concerns, and specs like "Google
Workspace logo: 320x132, under 30 KB" are pure packaging.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import tempfile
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


def _run(cmd: list[str], subject: Path) -> None:
    """Run `cmd`; a failure names `subject`, never a temporary file."""
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise SystemExit(f"imagine: {cmd[0]} {subject} failed: {proc.stderr.strip()[:500]}")


def fit(
    src: Path,
    dest: Path,
    size: str | None = None,
    max_kb: int | None = None,
    mode: str = "contain",
) -> Path:
    """Resize `src` to `size` (WxH) and/or compress under `max_kb`, into `dest`.

    Fit uses the upright pixels indicated by the source EXIF orientation.
    Mode "contain" letterboxes (onto transparency for .png/.webp/.avif/
    .tif/.tiff; white for the rest — including .gif, whose binary
    transparency would fringe on an anti-aliased resize — flattened with
    `-alpha remove` so any transparency the source carries composites
    against the background instead of being left to the destination
    encoder); "cover" center-crops.

    `dest` is replaced only after every step has succeeded; on failure it is
    left as it was, which keeps the source intact when the two are the same
    file. A symlink `dest` stays a symlink and its target gets the output. An
    existing destination keeps its permission bits.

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

    # The file actually written: `dest` itself, or what it links to.
    target = Path(os.path.realpath(dest))
    try:
        # Renaming over the target would bypass what a direct write respects.
        keep_mode = None
        if target.is_symlink() or target.exists():
            if not target.is_file():
                raise SystemExit(f"imagine: {dest} is not a regular file")
            if not os.access(target, os.W_OK):
                raise SystemExit(f"imagine: {dest} is not writable")
            keep_mode = stat.S_IMODE(target.stat().st_mode)

        # A directory, not a single file: `magick` can write more than the one
        # file it was asked for, and all of them have to go. Beside `target` so
        # that the final rename stays on one filesystem.
        with tempfile.TemporaryDirectory(prefix=".imagine-fit-", dir=target.parent) as work:
            result = _render(src, dest, Path(work), geometry, max_kb, mode)
            if keep_mode is not None:
                result.chmod(keep_mode)
            os.replace(result, target)
    except OSError as exc:
        raise SystemExit(f"imagine: could not write {dest}: {exc}") from exc
    return dest


def _render(
    src: Path,
    dest: Path,
    work: Path,
    geometry: str | None,
    max_kb: int | None,
    mode: str,
) -> Path:
    """Produce the image meant for `dest` inside `work` and return its path.

    The file names keep `dest`'s extension: `magick` picks the format from it.
    """
    full = work / f"full{dest.suffix}"
    cmd = ["magick", str(src), "-auto-orient"]
    if geometry is not None:
        if mode == "cover":
            cmd += ["-resize", f"{geometry}^", "-gravity", "center", "-extent", geometry]
        else:
            bg = "none" if dest.suffix.lower() in _ALPHA_OK else "white"
            cmd += ["-background", bg, "-resize", geometry,
                    "-gravity", "center", "-extent", geometry]
            if bg == "white":
                cmd += ["-alpha", "remove"]
    cmd.append(str(full))
    _run(cmd, src)
    if not full.is_file():
        raise SystemExit(
            f"imagine: magick did not write a single image for {dest.name} — "
            f"a multi-frame source is split into numbered files"
        )

    if max_kb is None or full.stat().st_size <= max_kb * 1024:
        return full

    # Walk color depth down until the byte budget is met, each time from the
    # full-colour image so that dithering does not compound.
    quantized = work / f"quantized{dest.suffix}"
    for colors in (255, 128, 64, 32):
        _run(["magick", str(full), "-dither", "FloydSteinberg",
              "-colors", str(colors), f"png8:{quantized}"], dest)
        if quantized.stat().st_size <= max_kb * 1024:
            return quantized
    raise SystemExit(
        f"imagine: could not get {dest.name} under {max_kb} KB "
        f"(currently {quantized.stat().st_size // 1024} KB) — try a smaller --size"
    )
