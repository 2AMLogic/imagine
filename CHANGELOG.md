# Changelog

## Unreleased

- **Behaviour change:** invalid numeric options are now rejected up front with
  exit code `2` and an `imagine: <option> ...` diagnostic on stderr, before
  any credential is resolved, any provider is called or `magick` is run:
  `gen` / `edit` take `--n` >= 1 and accept `--size` values of
  `1K`, `2K`, `4K`, or `WxH` with both sides >= 1
  (`--n 0` used to exit 0 silently without generating anything, and a `0`
  dimension was dropped from the Cloudflare request), and `fit` takes a `WxH`
  `--size` only (both sides >= 1; an aspect ratio such as `16:9` is refused
  rather than passed to `magick`) and `--max-kb` >= 1 (`--max-kb 0` used to
  skip both the PNG-destination check and the byte-budget pass, and a
  negative value ran every quantization step before failing). A malformed
  `--size` now also exits `2` on `gen` / `edit`, with the same
  message as before. All other failures keep exit code `1`.
- `fit` now creates missing directories in the `--out` path (`-o
  nested/dir/out.png`), as `gen` / `edit` already did for their output.
- `install.sh` now derives the `commands` list in `install-metadata.json` from
  the command files it actually copied. The metadata writer used to enumerate
  `commands/imagine/` with its own glob, which, unlike the copy loop, also
  matched hidden files such as `.draft.md` or an Emacs lock file (`.#gen.md`),
  so `commands` could name a command that was never installed.
- **Behaviour change:** `gen` / `edit` `--json` now prints the metadata records
  array to **stdout** instead of stderr, and suppresses the per-image path
  lines when it is set (each record already carries `path`). stdout is the
  machine stream — one JSON document under `--json`, path lines otherwise — and
  stderr is diagnostics only (applicability notes, format fallback, retries),
  so `json.loads(stdout)` works no matter what diagnostics fire.
- `fit` `contain` into an alpha-less destination now appends `-alpha remove`
  after the letterbox, compositing any transparency the source carries against
  the white background explicitly instead of leaving the result to the
  destination encoder. `.png`/`.webp`/`.avif`/`.tif`/`.tiff` destinations,
  `cover`, and the no-`size` passthrough are unchanged.
- `fit` `contain` now letterboxes onto transparency for `.avif`, `.tif` and
  `.tiff` destinations as well as `.png`/`.webp`: all five carry an alpha
  channel, and were previously flattened onto white. `.gif` stays on the white
  arm — its transparency is binary, so an anti-aliased resize onto `none` would
  fringe the edge pixels. `.jpg`, suffixless destinations, `cover` and the
  no-`size` passthrough are unchanged.
- `fit` now writes a provenance sidecar next to the fitted image
  (`<dest>.json`, e.g. `logo-fit.png.json`): `tool`, `operation: "fit"`,
  `size`/`max_kb`/`mode`, the source path and its sha256, the output's sha256,
  `created`, and — when the source has its own sidecar — its
  `prompt`/`provider`/`model`/`alias` under `source_record` (`null` when the
  source sidecar is absent, unreadable, or not valid JSON; a malformed source
  sidecar never fails the fit). stdout is unchanged: the destination path only.
- **Behaviour change:** `fit` now defaults the destination to `<name>-fit.png`
  regardless of the source extension (the `--out` help text already promised
  this, and the `--max-kb` byte-budget pass only emits PNG8). `--max-kb` with a
  non-PNG `--out` is refused up front with a clear message and writes nothing,
  and `contain` letterboxes onto white for alpha-less destinations (`.jpg`)
  instead of `-background none`.
- `gen` / `edit` now print a one-line `imagine: note:` on stderr when an option
  does not apply to the selected provider: `--param` or `--size WxH` on a Gemini
  model, and `--size 1K/2K/4K` on a Cloudflare model. Generation still proceeds
  and exits 0. All applicability notes — including the pre-existing `--ar is a
  Gemini option` and undocumented-aspect-ratio notes, whose wording is unchanged
  — are now emitted once per invocation rather than once per image under `--n`.
- `gen` / `edit` sidecars and `--json` records gain a `params` object holding the
  parsed `--param` values (`{}` when none were given), so two runs differing only
  in `--param` no longer write identical provenance. Recorded as requested, even
  on a provider that ignores `--param`.
- `install.sh` now writes `.claude/skills/imagine/install-metadata.json`
  (version, commit, layout_version, commands) and a gitignored
  `.install-local.json` sidecar (source path, installed_at), adding the sidecar
  to the target's `.gitignore`; `uninstall.sh` removes that line. Lets
  `/repo:update-tools` discover `imagine` (installer contract C5/C6).
- **Behaviour change:** `gen` / `edit` now sniff the returned image bytes
  (PNG / JPEG / WebP) and write the file under the real extension, so
  `-o out.png` becomes `out.jpg` when the provider returns JPEG. The actual
  path is printed on stdout and in `--json`, the sidecar is `<actual path>.json`,
  and a one-line stderr note is emitted. Sidecars gain `format` and `mime`.
  Unknown bytes keep the requested extension with `format: "unknown"`.
- Documented that `-o` is a stem hint and that step counts use `--param steps=N`
  (there is no `--steps` flag).
- `gen` / `edit` retry transient provider errors (HTTP 429/500/502/503/504,
  connection errors) up to 3 attempts with 1s/2s backoff, honouring
  `Retry-After` up to 30s. Each retry logs one stderr line. `--no-retry` or
  `IMAGINE_NO_RETRY=1` restores single-attempt behaviour.
- **Behaviour change:** `gen` / `edit` now print the same Cloudflare
  credentials guidance `doctor` does. With a `~/.cloudflare/<account>/workers-ai.env`
  present but no account selected, they say selection is required even with a
  single account and name `--cf-account <name>` / `IMAGINE_CF_ACCOUNT=<name>`,
  instead of only listing the accounts found. Both surfaces now format one
  helper, so the two copies cannot drift apart again.
- **Behaviour change:** `gen` / `edit` on a Gemini model without a key now exit
  with `imagine: Gemini credentials not found; set GEMINI_API_KEY (env or
  ~/.config/imagine/env); create at https://aistudio.google.com/apikey` instead
  of `GEMINI_API_KEY not found (…) — create one at …`. The guidance is the same
  one `doctor` prints (whose output is unchanged); both surfaces now format one
  helper, so the two copies cannot drift apart.

## 0.1.0 — 2026-07-28

Initial release.

- `imagine gen` / `edit` — Gemini (Nano Banana 2 / Pro / Lite) and Cloudflare
  Workers AI (FLUX.2 dev/klein, FLUX.1 schnell, Leonardo, SDXL) backends,
  reference images, aspect-ratio / size control, raw `--param` passthrough,
  JSON provenance sidecars.
- `imagine fit` — resize/compress to platform specs (contain or cover) via
  ImageMagick.
- `imagine models` / `imagine doctor` — routing table and credential /
  dependency diagnosis.
- Credential resolution: env → `~/.config/imagine/env` → `~/.cloudflare/
  <account>/workers-ai.env` (one-scoped-token-per-purpose convention).
- Claude Code skill pack: `/imagine:gen`, `/imagine:help`, `imagine` skill;
  marker-bounded installer/uninstaller in the Anvil/Repo style.
