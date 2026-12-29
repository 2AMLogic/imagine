"""imagine CLI: gen, edit, models, doctor, fit."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

from . import __version__, config
from .providers import DEFAULT_ALIAS, MODELS, Model, resolve
from .providers import cloudflare as cf
from .providers import gemini
from .postprocess import UsageError, fit as fit_image, pixel_size, validate_fit_options


def _slug(text: str, limit: int = 40) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:limit].rstrip("-") or "image"


def _parse_params(pairs: list[str]) -> dict:
    params: dict = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep:
            raise SystemExit(f"imagine: --param expects key=value, got '{pair}'")
        try:
            params[key] = json.loads(value)
        except json.JSONDecodeError:
            params[key] = value
    return params


def _out_base(out: str | None, prompt: str) -> Path:
    """The name of a run's single image: -o as given, else <prompt-slug>-<stamp>.png."""
    if out:
        return Path(out)
    return Path(f"{_slug(prompt)}-{time.strftime('%Y%m%d-%H%M%S')}.png")


def _numbered(base: Path, index: int) -> Path:
    """The index-th image of a run that writes several: foo.png -> foo-<index>.png."""
    return base.with_name(f"{base.stem}-{index}{base.suffix or '.png'}")


# format -> (canonical extension, mime, extensions accepted as already correct)
_FORMATS = {
    "png": (".png", "image/png", {".png"}),
    "jpeg": (".jpg", "image/jpeg", {".jpg", ".jpeg"}),
    "webp": (".webp", "image/webp", {".webp"}),
}


def _sniff_format(data: bytes) -> str:
    """Identify image bytes by magic number: png | jpeg | webp | unknown."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return "unknown"


def _actual_path(path: Path, fmt: str) -> Path:
    """Return path with the extension the bytes really need (unknown: unchanged)."""
    if fmt == "unknown":
        return path
    ext, _mime, accepted = _FORMATS[fmt]
    if path.suffix.lower() in accepted:
        return path
    return path.with_suffix(ext) if path.suffix else path.with_name(path.name + ext)


def _sidecar_path(image: Path) -> Path:
    """The JSON sidecar paired with an image: foo.png -> foo.png.json."""
    return image.with_suffix(image.suffix + ".json")


def _free_path(path: Path) -> Path:
    """path, or else the first of <stem>-1, <stem>-2, ... that is free.

    Free means nothing is at the image name or at its sidecar name. A symlink
    counts even when it dangles, so a write never goes through one.
    """
    candidate, n = path, 0
    while os.path.lexists(candidate) or os.path.lexists(_sidecar_path(candidate)):
        n += 1
        candidate = path.with_name(f"{path.stem}-{n}{path.suffix}")
    return candidate


def _write_sidecar(image: Path, record: dict) -> None:
    """Write a provenance record next to an image; the one writer for gen, edit and fit."""
    _sidecar_path(image).write_text(json.dumps(record, indent=2) + "\n")


def _check_writable(image: Path) -> None:
    """Exit if image or its sidecar cannot be written; changes nothing on disk."""
    for path in (image, _sidecar_path(image)):
        try:
            try:
                # No O_CREAT or O_TRUNC: an existing file is left exactly as it is.
                os.close(os.open(path, os.O_WRONLY))
            except FileNotFoundError:
                if os.path.islink(path):
                    # A write follows the link, and mkdir will not create its far side.
                    folder = Path(os.path.realpath(path)).parent
                else:
                    # mkdir creates what is missing below the nearest existing folder.
                    folder = path.parent
                    while not os.path.lexists(folder):
                        folder = folder.parent
                with tempfile.TemporaryFile(dir=folder):
                    pass
        except OSError as exc:
            raise SystemExit(f"imagine: cannot write {path}: {exc.strerror}") from None


def _rescue(data: bytes, ext: str, record: dict) -> str:
    """Save a paid-for image whose own path failed; return what to tell the user."""
    try:
        # mkdtemp makes a folder only this user can read.
        path = Path(tempfile.mkdtemp(prefix="imagine-")) / f"image{ext}"
        path.write_bytes(data)
    except OSError as exc:
        return f"saving it to a temporary folder also failed ({exc}); the image is lost"
    with contextlib.suppress(OSError):
        _write_sidecar(path, record)
    return f"image saved to {path}"


def _size_args(size: str | None) -> tuple[str | None, int | None, int | None]:
    """Split --size into (gemini imageSize, cloudflare width, height)."""
    if not size:
        return None, None, None
    if size.upper() in gemini.KNOWN_IMAGE_SIZES:
        return size.upper(), None, None
    width, height = pixel_size(size, forms="1K/2K/4K or WxH")
    return None, width, height


def _cloudflare_missing(accounts: list[str]) -> tuple[str, str]:
    """Status label + guidance when Cloudflare credentials do not resolve.

    One source of truth for both surfaces that report it (`doctor` and the
    `gen` / `edit` path), so the selection guidance added for issue #4 cannot
    drift between them again.
    """
    if accounts:
        return "NEEDS ACCOUNT", (
            f"found workers-ai.env for: {', '.join(accounts)}; select one with "
            "--cf-account <name> or IMAGINE_CF_ACCOUNT=<name> "
            "(selection is required even with a single account)"
        )
    return "MISSING", (
        "add a Workers AI-scoped token file: ~/.cloudflare/<account>/workers-ai.env "
        "(CLOUDFLARE_API_TOKEN + CLOUDFLARE_ACCOUNT_ID)"
    )


def _gemini_missing() -> tuple[str, str]:
    """Status label + guidance when the Gemini key does not resolve.

    One source of truth for both surfaces that report it (`doctor` and the
    `gen` / `edit` path), as `_cloudflare_missing` is for Cloudflare, so the
    guidance cannot drift between them.
    """
    return "MISSING", (
        "set GEMINI_API_KEY (env or ~/.config/imagine/env); "
        "create at https://aistudio.google.com/apikey"
    )


def _applicability_notes(
    model: Model,
    args: argparse.Namespace,
    image_size: str | None,
    width: int | None,
    params: dict,
) -> list[str]:
    """Notes for options the selected provider will ignore (once per run)."""
    notes: list[str] = []
    if model.provider == "gemini":
        if params:
            notes.append("--param is a Cloudflare option; Gemini models ignore it")
        if width is not None:
            notes.append("--size WxH is a Cloudflare option; "
                         "use --size 1K/2K/4K for Gemini models")
        if args.ar and args.ar not in gemini.KNOWN_ASPECT_RATIOS:
            notes.append(f"'{args.ar}' is not a documented aspect ratio; passing through")
        if args.cf_account:
            notes.append("--cf-account is a Cloudflare option; Gemini models ignore it")
    else:
        if args.ar:
            notes.append("--ar is a Gemini option; use --size WxH for Cloudflare models")
        if image_size is not None:
            notes.append("--size 1K/2K/4K is a Gemini option; "
                         "use --size WxH for Cloudflare models")
    return notes


def _generate(args: argparse.Namespace, prompt: str, refs: list[Path]) -> int:
    if args.n < 1:
        raise UsageError(f"--n must be >= 1, got {args.n}")
    model = resolve(args.model)
    for ref in refs:
        if not ref.is_file():
            raise SystemExit(f"imagine: reference image not found: {ref}")
    if refs and not model.supports_ref:
        raise SystemExit(
            f"imagine: {model.alias} does not take reference images — "
            f"use nano-banana / nano-banana-pro / flux-2-*"
        )

    image_size, width, height = _size_args(args.size)
    params = _parse_params(args.param or [])

    for note in _applicability_notes(model, args, image_size, width, params):
        print(f"imagine: note: {note}", file=sys.stderr)

    base = _out_base(args.out, prompt)
    if os.path.isdir(base):
        raise SystemExit(f"imagine: cannot write {base}: it is a directory; give a file name")
    # The names known before the call. A corrected or extra name can still fail
    # later, and _write rescues the image then.
    for name in [base] if args.n == 1 else [_numbered(base, i + 1) for i in range(args.n)]:
        _check_writable(name)

    records: list[dict] = []
    failed: list[Path] = []

    def _write(data: bytes, requested: Path) -> None:
        fmt = _sniff_format(data)
        path = _actual_path(requested, fmt)
        record = {
            "tool": f"imagine {__version__}",
            "provider": model.provider,
            "model": model.model_id,
            "alias": model.alias,
            "prompt": prompt,
            "refs": [str(r) for r in refs],
            "aspect_ratio": args.ar,
            "size": args.size,
            "params": params,
            "format": fmt,
            "mime": _FORMATS[fmt][1] if fmt != "unknown" else None,
            "sha256": hashlib.sha256(data).hexdigest(),
            "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }
        try:
            # Before looking for a free name: "new/../a.jpg" only resolves once "new" exists.
            path.parent.mkdir(parents=True, exist_ok=True)
            if path != requested:
                # Nobody asked for this name, so never replace what is already there.
                corrected, path = path, _free_path(path)
                taken = f" ({corrected} is taken)" if path != corrected else ""
            path.write_bytes(data)
            _write_sidecar(path, record)
        except OSError as exc:
            failed.append(path)
            saved = _rescue(data, _FORMATS[fmt][0] if fmt != "unknown" else "", record)
            print(f"imagine: cannot write {path}: {exc}; {saved}", file=sys.stderr)
            return
        if path != requested:
            print(f"imagine: provider returned {fmt.upper()}; wrote {path}{taken}",
                  file=sys.stderr)
        records.append({"path": str(path), **record})
        if not args.json:
            print(path)

    try:
        for _ in range(args.n):
            if model.provider == "gemini":
                key = config.gemini_key()
                if not key:
                    _, hint = _gemini_missing()
                    raise SystemExit(f"imagine: Gemini credentials not found; {hint}")
                images = gemini.generate(
                    model.model_id, prompt, key, refs=refs,
                    aspect_ratio=args.ar, image_size=image_size, retry=not args.no_retry,
                )
            else:
                token, account_id = config.cloudflare_credentials(args.cf_account)
                if not token or not account_id:
                    _, hint = _cloudflare_missing(config.cloudflare_accounts())
                    raise SystemExit(f"imagine: Cloudflare credentials not found; {hint}")
                images = cf.generate(
                    model.model_id, prompt, token, account_id, refs=refs,
                    width=width, height=height, params=params,
                    body_format=model.body_format, retry=not args.no_retry,
                )
            single = args.n == 1 and len(images) == 1
            for data in images:
                index = len(records) + len(failed) + 1
                _write(data, base if single else _numbered(base, index))
            if failed:
                raise SystemExit(1)  # do not pay for more images that cannot be written
    except (SystemExit, Exception):
        if not records:
            raise
        print(f"imagine: {len(records)} of {args.n} images written", file=sys.stderr)
        if args.json:
            print(json.dumps(records, indent=2))
        raise
    if args.json:
        print(json.dumps(records, indent=2))
    return 0


def cmd_gen(args: argparse.Namespace) -> int:
    return _generate(args, args.prompt, [Path(r) for r in (args.ref or [])])


def cmd_edit(args: argparse.Namespace) -> int:
    refs = [Path(args.image)] + [Path(r) for r in (args.ref or [])]
    if args.model is None:
        args.model = DEFAULT_ALIAS  # editing wants a ref-capable default
    return _generate(args, args.instruction, refs)


def cmd_models(args: argparse.Namespace) -> int:
    width = max(len(m.alias) for m in MODELS)
    for model in MODELS:
        default = " (default)" if model.alias == DEFAULT_ALIAS else ""
        refs = " [ref-images]" if model.supports_ref else ""
        print(f"{model.alias:<{width}}  {model.provider:<10}  {model.model_id}{default}")
        print(f"{'':<{width}}  {'':<10}  {model.note}{refs}")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    failures = 0

    key = config.gemini_key()
    if not key:
        status, hint = _gemini_missing()
        print(f"gemini      {status}  {hint}")
        failures += 1
    else:
        error = gemini.check(key, resolve("nano-banana").model_id)
        print(f"gemini      {'OK' if error is None else 'FAIL     ' + error}")
        failures += error is not None

    token, account_id = config.cloudflare_credentials(args.cf_account)
    if not token or not account_id:
        status, hint = _cloudflare_missing(config.cloudflare_accounts())
        print(f"cloudflare  {status}  {hint}")
        failures += 1
    else:
        error = cf.check(token, account_id)
        print(f"cloudflare  {'OK' if error is None else 'FAIL     ' + error}")
        failures += error is not None

    import shutil as _shutil
    print(f"magick      {'OK' if _shutil.which('magick') else 'MISSING  brew install imagemagick (needed for `imagine fit`)'}")
    return 1 if failures else 0


def _file_sha256(path: Path) -> str:
    """Hex SHA-256 of a file, streamed so its bytes are never held in memory."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def cmd_fit(args: argparse.Namespace) -> int:
    validate_fit_options(args.size, args.max_kb)
    src = Path(args.image)
    if not src.is_file():
        raise SystemExit(f"imagine: no such file: {src}")
    dest = Path(args.out) if args.out else src.with_name(f"{src.stem}-fit.png")
    source_sha256 = _file_sha256(src)
    fit_image(src, dest, size=args.size, max_kb=args.max_kb, mode=args.mode)
    source_record = None
    source_sidecar = _sidecar_path(src)
    if source_sidecar.is_file():
        try:
            meta = json.loads(source_sidecar.read_text())
        except (OSError, ValueError):
            meta = None
        if isinstance(meta, dict):
            if meta.get("operation") == "fit":
                # A fit record holds the generation fields one level down.
                carried = meta.get("source_record")
                source_record = carried if isinstance(carried, dict) else None
            else:
                source_record = {k: meta.get(k) for k in ("prompt", "provider", "model", "alias")}
    record = {
        "tool": f"imagine {__version__}",
        "operation": "fit",
        "size": args.size,
        "max_kb": args.max_kb,
        "mode": args.mode,
        "source": str(src),
        "source_sha256": source_sha256,
        "sha256": _file_sha256(dest),
        "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "source_record": source_record,
    }
    _write_sidecar(dest, record)
    print(dest)
    return 0


def _add_generation_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--model", "-m", help=f"model alias or raw id (default: {DEFAULT_ALIAS})")
    parser.add_argument("--ar", help="aspect ratio, e.g. 16:9, 21:9 (Gemini models)")
    parser.add_argument("--size", help="1K/2K/4K (Gemini) or WxH pixels (Cloudflare)")
    parser.add_argument("--ref", action="append", metavar="IMAGE",
                        help="reference image (repeatable)")
    parser.add_argument("--out", "-o", help="output path (default: <prompt-slug>-<stamp>.png)")
    parser.add_argument("--n", type=int, default=1, help="number of images (default 1)")
    parser.add_argument("--cf-account", help="account dir under ~/.cloudflare (or IMAGINE_CF_ACCOUNT)")
    parser.add_argument("--param", action="append", metavar="K=V",
                        help="raw provider parameter passthrough (repeatable)")
    parser.add_argument("--no-retry", action="store_true",
                        help="single attempt; don't retry transient provider errors "
                             "(or set IMAGINE_NO_RETRY=1)")
    parser.add_argument("--json", action="store_true",
                        help="print metadata records as a JSON array to stdout "
                             "(replaces the per-image path lines; diagnostics stay on stderr)")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="imagine",
        description="AI image generation CLI — Gemini (Nano Banana) and Cloudflare Workers AI.",
    )
    parser.add_argument("--version", action="version", version=f"imagine {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_gen = sub.add_parser("gen", help="generate image(s) from a prompt")
    p_gen.add_argument("prompt")
    _add_generation_options(p_gen)
    p_gen.set_defaults(func=cmd_gen)

    p_edit = sub.add_parser("edit", help="edit an image with a natural-language instruction")
    p_edit.add_argument("image")
    p_edit.add_argument("instruction")
    _add_generation_options(p_edit)
    p_edit.set_defaults(func=cmd_edit)

    p_models = sub.add_parser("models", help="list model aliases and routing")
    p_models.set_defaults(func=cmd_models)

    p_doctor = sub.add_parser("doctor", help="check credentials and dependencies")
    p_doctor.add_argument("--cf-account", help="account dir under ~/.cloudflare")
    p_doctor.set_defaults(func=cmd_doctor)

    p_fit = sub.add_parser("fit", help="resize/compress an image to a platform spec")
    p_fit.add_argument("image")
    p_fit.add_argument("--size", help="target WxH, e.g. 320x132")
    p_fit.add_argument("--max-kb", type=int, help="byte budget in KB")
    p_fit.add_argument("--mode", choices=("contain", "cover"), default="contain",
                       help="contain = letterbox (transparent for .png/.webp/.avif/"
                            ".tif/.tiff, white otherwise incl. .gif), cover = center-crop")
    p_fit.add_argument("--out", "-o", help="output path (default: <name>-fit.png)")
    p_fit.set_defaults(func=cmd_fit)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except UsageError as exc:
        print(f"imagine: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
