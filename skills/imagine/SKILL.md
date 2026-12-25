---
name: imagine
description: Generate and edit AI images from the terminal via the imagine CLI — Gemini (Nano Banana) and Cloudflare Workers AI backends. Use for logos, brand assets, figures, deck art, concept renders, and fitting images to platform specs.
---

# imagine — AI image generation

`imagine` is a renderer-tier CLI, invoked like `marp` or `mmdc`: prompt in,
image file + JSON metadata sidecar out. Source: https://github.com/rjwalters/imagine

## Model routing

| Alias | When to use |
|---|---|
| `nano-banana` (default) | General work; strong in-image text; accepts reference images |
| `nano-banana-pro` | Final brand assets, layout precision, exact typography |
| `nano-banana-lite` | High-volume drafts |
| `flux-2-dev` | Photorealism, multi-reference composition |
| `flux-2-klein` / `-4b` | Fast unified generation + editing on Cloudflare |
| `flux-schnell` | Cheapest drafts |
| `lucid-origin` / `phoenix` | Leonardo styles, good text adherence |
| `sdxl` | Open-weights baseline |

Run `imagine models` for the live table. Raw ids (`@cf/...`, `gemini-*`) also work.

## Commands

```bash
imagine gen "PROMPT" [-m MODEL] [--ar 16:9] [--size 2K|WxH] [--ref img.png] [-o out.png] [--n 3]
imagine edit input.png "INSTRUCTION" [-m MODEL] [-o out.png]   # ref-capable models only
imagine fit img.png --size 320x132 --max-kb 30 [--mode contain|cover]
imagine doctor        # credential + dependency check; run this first on any failure
```

Every output `foo.png` gets a `foo.png.json` sidecar (prompt, model, format,
mime, `params`, sha256, timestamp) — treat the pair as one artifact and keep
them together. `params` holds the `--param` values as you passed them (`{}`
when you passed none). `fit` output gets one too: `foo-fit.png.json` records
`tool`, `operation: "fit"`, the `--size`/`--max-kb`/`--mode` arguments, the
source path and sha256, the output's sha256, and the generating
`prompt`/`provider`/`model`/`alias` under `source_record` when the source has a
sidecar (`null` otherwise). Fitting a `fit` output carries its `source_record`
forward, so multi-step packaging keeps the prompt and model.

**`-o` is a stem hint, not a format request.** imagine never transcodes: the
file keeps the provider's bytes, and the extension follows them (Gemini often
returns JPEG, so `-o out.png` writes `out.jpg` plus `out.jpg.json`, with a
`imagine: provider returned JPEG; wrote out.jpg` note on stderr). Read the real
path from stdout or `--json` — both live on stdout: one path line per image, or
one JSON metadata array when `--json` is set (each record carries `path`;
stderr is diagnostics only). Then branch on the sidecar `format`
(`png|jpeg|webp|unknown`) / `mime` rather than the extension you asked for.

**A failed `--n` batch keeps what it already wrote.** Each image is written as
its call returns, so when a later call fails the command exits nonzero but
every path it printed is on disk with its sidecar (stderr says
`imagine: <written> of <n> images written` before the error). Keep those; give
a follow-up run for the missing images a different `-o`, since numbering starts
at `-1` again.

**Overwriting:** a corrected name never replaces anything. If `out.jpg` or
`out.jpg.json` is already there (your input image included), the result goes to
the next free name (`out-1.jpg`, `out-2.jpg`, ...), so an older `out.jpg` is
not the new image. A name that needs no correction is overwritten as usual
(`imagine edit a.jpg "..." -o a.jpg` edits in place on a JPEG response).

There is no `--steps` flag; pass step counts through the provider passthrough,
e.g. `--param steps=4`.

## Workflow guidance for agents

- **Look at what you generated.** Read the output image and judge it against
  the request before declaring success; iterate with `imagine edit` or a
  revised prompt.
- **Style matching:** pass existing brand art via `--ref` and describe the
  delta, rather than describing the style from scratch.
- **Exact text in images:** put the literal words in quotes in the prompt and
  say "spelled exactly"; prefer `nano-banana-pro` when typography must be right.
- **Platform specs** (favicon, Google Workspace logo 320x132 <30KB, OG image
  1200x630, ...): generate large, then `imagine fit` — never ask the model for
  tiny pixel dimensions directly.
- **Transparent backgrounds / app icons:** do not ask for transparency in the
  prompt. The tested Gemini models (`nano-banana`, `nano-banana-pro`) returned
  opaque 3-channel RGB PNGs with a *drawn* checkerboard or white fill where
  "transparent background" was requested, and re-wording did not change that.
  Generate the artwork full-bleed on a plain solid background, then crop and
  mask locally with ImageMagick (squircle example, adjust sizes to taste):

  ```bash
  magick art.png -fuzz 10% -trim +repage -resize 824x824^ -gravity center -extent 824x824 \
    \( +clone -alpha extract -fill black -colorize 100 \
       -fill white -draw 'roundrectangle 0,0 823,823 185,185' \) \
    -alpha off -compose CopyOpacity -composite \
    -background none -gravity center -extent 1024x1024 icon.png
  magick identify -format '%[channels]\n' icon.png   # expect an alpha channel
  ```
- **Anvil integration:** figurer/critic roles shell out to `imagine` exactly
  like other renderers; write outputs into the version directory under the
  thread's assets, sidecars included.

## Credentials

- Gemini: `GEMINI_API_KEY` in the environment or `~/.config/imagine/env`.
- Cloudflare: `CLOUDFLARE_API_TOKEN` + `CLOUDFLARE_ACCOUNT_ID`, or
  `--cf-account <name>` reading `~/.cloudflare/<name>/workers-ai.env`
  (a Workers AI-scoped token file, per the one-token-per-purpose convention).

`imagine doctor` reports exactly what is missing and where to get it.
