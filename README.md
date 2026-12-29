# Imagine

**AI image generation as a renderer-tier CLI, plus Claude Code skills.**

Imagine turns state-of-the-art image models into a boring, dependable command-line renderer — the `marp` of AI images. Agent workflows shell out to it, get a PNG plus a JSON provenance sidecar back, and stay in charge of the loop (prompt, look, revise). Backends: **Gemini (Nano Banana family)** and **Cloudflare Workers AI** (FLUX, Leonardo, SDXL).

**Sibling projects:** [Anvil](https://github.com/rjwalters/anvil) orchestrates long-form artifact creation — its figurer roles can shell out to Imagine the way they shell out to `marp` or `mmdc`. [Loom](https://github.com/rjwalters/loom) orchestrates AI development workers. [Repo](https://github.com/rjwalters/repo) keeps any repository healthy. All install side by side.

## Quickstart

```bash
uv tool install git+https://github.com/rjwalters/imagine   # installs `imagine`
imagine doctor                                              # tells you exactly what's missing
imagine gen "a neon owl badge, glowing orange tube letters" -o owl.png
imagine edit owl.png "recolor the lettering to electric blue"
imagine fit owl.png --size 320x132 --max-kb 30              # platform-spec packaging
```

Generated images are opaque RGB: asking for a "transparent background" yields a drawn checkerboard or white fill, not an alpha channel. For real transparency, generate full-bleed and mask locally (see `skills/imagine/SKILL.md`).

## Models

| Alias | Provider | Best for |
|---|---|---|
| `nano-banana` (default) | Gemini | General work, in-image text, reference-image edits |
| `nano-banana-pro` | Gemini | Final brand assets, exact typography, layout control |
| `nano-banana-lite` | Gemini | High-volume drafts |
| `flux-2-dev` | Cloudflare | Photorealism, multi-reference |
| `flux-2-klein` / `flux-2-klein-4b` | Cloudflare | Fast unified gen + edit |
| `flux-schnell` | Cloudflare | Cheapest drafts |
| `lucid-origin`, `phoenix` | Cloudflare | Leonardo styles, text adherence |
| `sdxl` | Cloudflare | Open-weights baseline |

`imagine models` prints the live table. Raw ids (`@cf/vendor/model`, `gemini-*`) route by shape, so new provider models work without a release.

## Credentials

One key per provider, resolved from (in order) the process environment, `~/.config/imagine/env`, then provider stores:

- **Gemini** — `GEMINI_API_KEY` ([create](https://aistudio.google.com/apikey)).
- **Cloudflare** — `CLOUDFLARE_API_TOKEN` + `CLOUDFLARE_ACCOUNT_ID`, or `--cf-account <name>` / `IMAGINE_CF_ACCOUNT=<name>` reading `~/.cloudflare/<name>/workers-ai.env`. That follows the one-scoped-token-per-purpose convention: create a token scoped to **Account → Workers AI → Read+Edit**, nothing else.

## Output contract

Every image `imagine` writes is half of a pair: next to it sits a JSON sidecar recording where the bytes came from (`foo.png` → `foo.png.json`). The pair is the artifact; downstream workflows (Anvil threads, brand repos) should move them together. The tables below are the complete key list for each record. `tests/test_sidecar_contract.py` parses them and compares them with records the CLI writes, so the CLI and this section change together.

**File names and overwriting.** `-o` is a stem hint: nothing is transcoded, so when the provider's format does not match the extension, the extension is corrected (`-o out.png` writes `out.jpg` for a JPEG response). The same applies to the names `imagine` derives itself (the `--n` suffixes and the default `<prompt-slug>-<stamp>.png`).

- **A corrected name never replaces anything.** If the image or its `.json` sidecar is already there — an input image, an earlier result, a symlink — the output goes to the next free name (`out-1.jpg`, `out-2.jpg`, …). Running the same `-o out.png` command twice with JPEG responses keeps both results.
- **A name that needs no correction is overwritten**, so `imagine edit a.jpg "…" -o a.jpg` edits in place when the provider returns JPEG.

Always take the written path from stdout or `--json`.

**Paths that cannot be written (`gen` / `edit`).** The output path is checked before the provider is called, so nothing is billed for a run that is refused. The command exits nonzero with an `imagine: cannot write …` message when `-o` names a directory (with or without an extension), when the folder cannot be written or created, or when an existing image or `.json` sidecar cannot be written. With `--n` above 1 the numbered names are checked. The check creates no folder and leaves no file behind.

The check cannot foresee everything: the final name can depend on the returned bytes, and a disk can fill or a path can change during the call. If writing the image or its sidecar then fails, `imagine` saves the pair in a new temporary folder that only you can read, prints that path on stderr, and exits nonzero (if that save fails too, it says the image is lost). The saved image is not listed on stdout. Images from the same provider response are still written or saved, no further calls are made, and earlier images of an `--n` batch are reported as usual. A failed write can leave a partial file, or an image without its sidecar, at the requested path.

### `gen` / `edit` sidecar (`<image>.json`)

| Key | Type | Value |
|---|---|---|
| `tool` | string | `imagine <version>` |
| `provider` | string | `gemini` or `cloudflare` |
| `model` | string | provider model id used for the request |
| `alias` | string | canonical alias for a registered model (e.g. `nano-banana` for `gemini-3.1-flash-image`), or the raw id for an unregistered model |
| `prompt` | string | the prompt (`gen`) or the instruction (`edit`) |
| `refs` | array of strings | reference image paths; for `edit` the edited image comes first |
| `aspect_ratio` | string or null | `--ar` as given |
| `size` | string or null | `--size` as given |
| `params` | object | `--param` values; `{}` when none were given |
| `format` | string | `png`, `jpeg`, `webp` or `unknown`, sniffed from the bytes |
| `mime` | string or null | `image/png`, `image/jpeg` or `image/webp`; null when `format` is `unknown` |
| `sha256` | string | hex SHA-256 of the written bytes |
| `created` | string | local timestamp, `YYYY-MM-DDTHH:MM:SS+HHMM` |

### `gen` / `edit` `--json` records

`gen` / `edit` use two streams. **stdout is the machine stream**: without `--json` it carries one written-image path per line; with `--json` it carries exactly one JSON array of metadata records. **stderr is diagnostics only** — applicability notes, format-fallback notes, retry lines, the partial-batch report — so `json.loads(stdout)` succeeds on any successful run and on any failed run that got as far as writing an image, whatever stderr says. Each record has every key in the sidecar table above, plus:

| Key | Type | Value |
|---|---|---|
| `path` | string | path of the written image |

Each image is written, with its sidecar, as soon as its provider call returns, so a run is not all-or-nothing. If a call in an `--n` batch fails, the images already written stay where they are, their path lines (or, under `--json`, one array holding exactly their records) are already on stdout, stderr reports `imagine: <written> of <n> images written` ahead of the provider's error, and the exit code is nonzero. A failure before any image is written prints nothing on stdout, as before. Names never depend on how a run ends: with `--n` above 1, or when a call returns more than one image, files are numbered from `-1` in the order written (`out-1.png`, `out-2.png`, …); with `--n 1` a single returned image keeps the plain name.

### `fit` sidecar (`<dest>.json`)

`imagine fit` writes its sidecar the same way (`foo-fit.png` → `foo-fit.png.json`):

| Key | Type | Value |
|---|---|---|
| `tool` | string | `imagine <version>` |
| `operation` | string | always `fit` |
| `size` | string or null | `--size` as given |
| `max_kb` | integer or null | `--max-kb` as given |
| `mode` | string | `contain` or `cover` |
| `source` | string | path of the source image |
| `source_sha256` | string | hex SHA-256 of the source bytes before fitting |
| `sha256` | string | hex SHA-256 of the written bytes |
| `created` | string | local timestamp, `YYYY-MM-DDTHH:MM:SS+HHMM` |
| `source_record` | object or null | the four fields below, taken from the source sidecar, or `null` (see `fit` `source_record`) |

### `fit` `source_record`

`gen` and `edit` write all four source fields as strings. What `fit` records depends on the source sidecar:

- **A `fit` sidecar** (`operation` is `fit`): its `source_record` is carried forward unchanged, so fitting a fitted image keeps the original generation fields however many times it is repeated. If that value is not an object (`null`, missing or malformed), `source_record` is `null`. `source` and `source_sha256` still describe the immediate source.
- **Any other JSON object**: each value is copied verbatim, preserving its JSON type, with `null` for each missing key.
- **No sidecar, or one that is not a JSON object**: `source_record` is `null`.

| Key | Type | Value |
|---|---|---|
| `prompt` | any JSON value | the source's `prompt` |
| `provider` | any JSON value | the source's `provider` |
| `model` | any JSON value | the source's `model` |
| `alias` | any JSON value | the source's `alias` |

## Errors and retries

Every failure is one `imagine: …` line on stderr and a nonzero exit code. Transient failures — a 429, 500, 502, 503 or 504 reply, or a connection that fails or drops before the reply is fully read — are retried with backoff, three attempts in all (`--no-retry` or `IMAGINE_NO_RETRY=1` makes it one). A successful reply that arrives intact but cannot be used is not retried, because the image may already have been billed. If it is not a JSON object, such as a proxy's HTML error page, the message gives the provider, the model, the content type and a short excerpt of the body; if its image data is not valid base64, the message gives the provider, the model and the decoder's reason. The request's API key or token is replaced with `[redacted]` wherever a reply echoes it.

## Claude Code skills

```bash
./install.sh /path/to/consumer-repo    # or `.`
```

Installs `/imagine:gen` and `/imagine:help` commands plus the `imagine` skill into the target's `.claude/`, and appends one marker-bounded block to its `CLAUDE.md` (replaced in place on re-install; `./uninstall.sh` removes exactly what was written). It also writes a tracked `.claude/skills/imagine/install-metadata.json` (version, commit, layout version, commands) and a gitignored sidecar `.install-local.json` (source clone path, install time), so `/repo:update-tools` can discover `imagine` per the Repo installer contract (C5/C6); the sidecar's line is added to the target's `.gitignore`. The skill teaches the agent the loop that makes generation actually work: route to the right model, pass brand art as `--ref`, **look at the output**, iterate, then `fit` to the platform spec.

## Development

```bash
uv sync
uv run pytest
uv run imagine models
```

Stdlib-only runtime (no dependencies); `magick` (ImageMagick) is required only by `imagine fit`.

## License

MIT
