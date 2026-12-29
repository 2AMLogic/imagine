# Changelog

## Unreleased

- **Fix:** a connection that drops partway through a provider reply, or a
  proxy that answers with something other than an HTTP status line, now ends
  in a one-line `imagine: <provider> connection error for <model>: …` message
  instead of a Python traceback. These are retried like the other connection
  errors (three attempts; one with `--no-retry` or `IMAGINE_NO_RETRY`), as are
  429, 500, 502, 503 and 504 replies. A 2xx reply that is not a JSON object,
  such as a proxy's HTML error page, now gives one line naming the provider,
  the model, the content type and a short excerpt of the body. Image data that
  is not valid base64 (including an empty or null field) gives one line naming
  the provider, the model and the decoder's reason. Neither is retried, since
  the image may already have been billed. Image data
  must now be valid base64 (whitespace is ignored): characters outside the
  alphabet used to be dropped silently, and the result written as an image.
  `doctor` reports an unusable reply instead of crashing or printing `OK`. The
  request's API key or token is replaced with `[redacted]` wherever a reply
  echoes it, and HTTP error bodies are shown on one line.
- **Fix (behaviour change):** `gen` / `edit` check the output path before
  calling the provider. A `-o` that names a directory, sits in a folder that
  cannot be written or created, or would overwrite a read-only image or
  sidecar is now refused with an `imagine: cannot write …` message and nothing
  is billed. These used to fail with a traceback after the paid call, losing
  the image. `-o d` where `d` is a directory used to write `d.png` beside it,
  and `-o d.png --n 2` where `d.png` is a directory used to write `d-1.png`
  and `d-2.png`; both are now refused. If a write still fails after the image
  arrives, the image and sidecar are saved in a private temporary folder, its
  path is printed on stderr, and the exit code is nonzero.
- **Behaviour change:** `gen` / `edit` now write each image and its sidecar as
  soon as its provider call returns, instead of after every call of an `--n`
  batch has succeeded. A call failing partway through a batch used to throw
  away the images already returned, although each had been billed; they now
  stay on disk with their stdout path lines, under `--json` stdout still
  carries one array holding exactly their records, stderr reports
  `imagine: <written> of <n> images written` ahead of the provider's error,
  and the exit code stays nonzero. A failure before the first image is
  written is unchanged: no files, the same message, the same exit code.
  File names no longer depend on how the run ends: with `--n` above 1 they
  are numbered from `-1` in the order written, as before, and `--n 1` still
  gives a single returned image the plain name, so the names, records and
  streams of a fully successful run are unchanged.
- **Fix (behaviour change):** `gen` / `edit` no longer overwrite a file under a
  name you did not ask for. When the extension is corrected to the provider's
  format and the image or sidecar at that name already exists, the output goes
  to the next free name (`photo-1.jpg`, `photo-2.jpg`, …). Before,
  `edit photo.jpg "..." -o photo.png` with a JPEG response replaced the source
  photo. Running the same `-o out.png` command twice with JPEG responses now
  keeps both results, instead of the second replacing `out.jpg`. A name that
  needs no correction is still overwritten.
- **Fix:** `fit` on an image that `fit` produced now carries the source
  sidecar's `source_record` forward, so two-step packaging (resize, then
  compress) keeps the original `prompt`, `provider`, `model` and `alias`. It
  used to record all four as `null`. A `fit` source whose `source_record` is
  `null`, missing or not an object now gives `null`. Sidecars that have already
  lost the data are not repaired.
- **Fix:** a `fit` that fails — the `--max-kb` budget cannot be met, or `magick`
  errors — now leaves the destination unchanged. It used to overwrite it first,
  so an in-place fit that missed its budget destroyed the source (left at 32
  colours, beside a sidecar still describing the original), and a fit to a new
  path left an over-budget file behind. The work is done in a temporary
  directory beside the destination and renamed over it only on success; a
  symlink destination stays a symlink and an existing file keeps its permission
  bits. The directory holding the destination must therefore be writable.
- Each `--max-kb` colour step now quantizes the resized full-colour image
  instead of the previous step's output, so dithering no longer compounds.

## 0.2.0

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
- **Behaviour change:** `gen` / `edit` `--json` now prints the metadata records
  array to **stdout** instead of stderr, and suppresses the per-image path
  lines when it is set (each record already carries `path`). stdout is the
  machine stream — one JSON document under `--json`, path lines otherwise — and
  stderr is diagnostics only (applicability notes, format fallback, retries),
  so `json.loads(stdout)` works no matter what diagnostics fire.
- **Behaviour change:** `fit` now defaults the destination to `<name>-fit.png`
  regardless of the source extension (the `--out` help text already promised
  this, and the `--max-kb` byte-budget pass only emits PNG8). `--max-kb` with a
  non-PNG `--out` is refused up front with a clear message and writes nothing,
  and `contain` letterboxes onto white for alpha-less destinations (`.jpg`)
  instead of `-background none`.
- **Behaviour change:** `gen` / `edit` now sniff the returned image bytes
  (PNG / JPEG / WebP) and write the file under the real extension, so
  `-o out.png` becomes `out.jpg` when the provider returns JPEG. The actual
  path is printed on stdout and in `--json`, the sidecar is `<actual path>.json`,
  and a one-line stderr note is emitted. Sidecars gain `format` and `mime`.
  Unknown bytes keep the requested extension with `format: "unknown"`.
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
- FLUX.2 models on Cloudflare (`flux-2-dev`, `flux-2-klein`, `flux-2-klein-4b`)
  now send `multipart/form-data`; every other Cloudflare model still sends
  JSON. All Cloudflare requests used to be JSON, so `gen` / `edit` on
  `flux-2-dev` failed with HTTP 400 (code 5006, `required properties at '/'
  are 'multipart'`). Reference images go in numbered file parts
  (`input_image_0`, `input_image_1`, …) and `--param` values are sent as form
  fields. **No live request has been verified:** the tests cover request
  construction and response parsing against mocked responses only, so whether
  Cloudflare accepts these requests, and the reference-image part name, are
  still open (#58). `flux-2-dev` and `flux-2-klein` were reported failing on
  JSON; `flux-2-klein-4b` is set to multipart on the assumption that the
  FLUX.2 family shares the requirement.
- `imagine doctor` now reports `cloudflare  NEEDS ACCOUNT` instead of `MISSING`
  when a `~/.cloudflare/<account>/workers-ai.env` file exists but no account
  is selected. The hint lists the accounts found, names `--cf-account <name>`
  and `IMAGINE_CF_ACCOUNT=<name>`, and says selection is required even with a
  single account. `MISSING` is kept for when no such file exists. The failure
  count and exit code are unchanged.
- `fit` now creates missing directories in the `--out` path (`-o
  nested/dir/out.png`), as `gen` / `edit` already did for their output.
- `install.sh` now derives the `commands` list in `install-metadata.json` from
  the command files it actually copied. The metadata writer used to enumerate
  `commands/imagine/` with its own glob, which, unlike the copy loop, also
  matched hidden files such as `.draft.md` or an Emacs lock file (`.#gen.md`),
  so `commands` could name a command that was never installed.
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
- `gen` / `edit` now print a one-line `imagine: note:` on stderr when an option
  does not apply to the selected provider: `--param` or `--size WxH` on a Gemini
  model, and `--size 1K/2K/4K` on a Cloudflare model. Generation still proceeds
  and exits 0. All applicability notes — including the pre-existing `--ar is a
  Gemini option` and undocumented-aspect-ratio notes, whose wording is unchanged
  — are now emitted once per invocation rather than once per image under `--n`.
- `--cf-account` on a Gemini model is noted the same way (`imagine: note:
  --cf-account is a Cloudflare option; Gemini models ignore it`), once per run;
  the run still proceeds and exits 0. Only the explicit flag is noted: an
  ambient `IMAGINE_CF_ACCOUNT` without `--cf-account` stays silent.
- `gen` / `edit` sidecars and `--json` records gain a `params` object holding the
  parsed `--param` values (`{}` when none were given), so two runs differing only
  in `--param` no longer write identical provenance. Recorded as requested, even
  on a provider that ignores `--param`.
- `install.sh` now writes `.claude/skills/imagine/install-metadata.json`
  (version, commit, layout_version, commands) and a gitignored
  `.install-local.json` sidecar (source path, installed_at), adding the sidecar
  to the target's `.gitignore`; `uninstall.sh` removes that line. Lets
  `/repo:update-tools` discover `imagine` (installer contract C5/C6).
- Documented that `-o` is a stem hint and that step counts use `--param steps=N`
  (there is no `--steps` flag).
- Documented that generated images are opaque RGB: a "transparent background"
  prompt yields a drawn checkerboard or white fill, not an alpha channel. The
  `imagine` skill gains a full-bleed-then-mask ImageMagick recipe (crop,
  squircle mask, `CopyOpacity`) for real transparency, the `/imagine:gen`
  review step checks for an alpha channel and re-prompts for it at most once,
  and the README `edit` example no longer asks for a transparent background.
  The recipe was adapted from a reported workflow and was not executed when it
  was written.
- The README's "Output contract" section now lists every sidecar field for
  `gen`, `edit` and `fit`, and `tests/test_sidecar_contract.py` checks the
  documented field lists against records the CLI writes.
- `gen` / `edit` retry transient provider errors (HTTP 429/500/502/503/504,
  connection errors) up to 3 attempts with 1s/2s backoff, honouring
  `Retry-After` up to 30s. Each retry logs one stderr line. `--no-retry` or
  `IMAGINE_NO_RETRY=1` restores single-attempt behaviour.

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
