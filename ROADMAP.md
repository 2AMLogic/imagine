# Roadmap

Imagine is a renderer-tier CLI (`gen`, `edit`, `fit`, `models`, `doctor`) plus
Claude Code skills that turn image models into a dependable command an agent
workflow can shell out to.

Last revised 2026-12-24.

`WORK_PLAN.md` is a generated view of tracker label state and `WORK_LOG.md` a
generated log of merges; this file is the hand-maintained plan they do not
carry: what is evidenced, what comes next, and why.

## Where it stands

Status lives in `WORK_LOG.md` (merges, closed issues), `WORK_PLAN.md` (label
state), `uv run pytest -q` (test state) and `CHANGELOG.md` (releases).

Not evidenced:

- The multipart reference-image field name `input_image_<n>` is marked
  "unverified against the live schema" in `imagine/providers/cloudflare.py`.

## Next

- **Tag 0.2.0 — waiting for a maintainer.** The release prep is in place
  (#93): `CHANGELOG.md` has a `0.2.0` heading, `VERSION` says `0.2.0`, and
  `tests/test_version.py` fails if the two ever disagree. Creating the tag
  and the GitHub release is the remaining step. The 0.2.0 notes mark the
  FLUX.2 multipart fix as not verified live (see "Blocked and waiting").
- **Sidecar schema reference.** Done (#88): the README's "Output contract"
  section lists every sidecar field for `gen`, `edit` and `fit`, and
  `tests/test_sidecar_contract.py` checks the documented field lists against
  records the CLI writes.

## Later

- **Pass `--param` through to Gemini.** Question first: which level of the
  request a key maps to (`generationConfig`, `imageConfig`, or top level), and
  whether that can be stated without a live call.
- **Real alpha output.** Issue #1 was closed by documenting the mask recipe.
  Question first: whether a `fit` or new subcommand should apply the documented
  ImageMagick mask, or whether the recipe in the skill is the intended end
  state.
- **Default backend after the Gemini exception.** `CLAUDE.md` describes Gemini
  here as a time-bounded exception. Question first: which alias becomes the
  default, and which Cloudflare model covers reference-image edits, when that
  ends.

## Blocked and waiting

- **Live check of FLUX.2 reference images.** The multipart `input_image_<n>`
  field name is unverified in code. Provider credentials stay attended
  (`CLAUDE.md`), so this waits for an attended run of
  `imagine edit <image> "<instruction>" -m flux-2-klein`; if the field name is
  wrong, the fix ships with a recorded fixture.
- **PR #7, Renovate configuration.** Opened 2026-09-21 with no review label;
  closed unmerged on 2026-11-15 — Renovate not adopted.

## Not planned

- Transcoding generated images. `-o` is a stem hint and the file keeps the
  provider's bytes (`skills/imagine/SKILL.md`).
- Runtime dependencies. The CLI stays stdlib-only; packaging work that needs
  more goes through `magick` in `fit`.
- Live provider calls in tests, or provider credentials on unattended workers
  (`CLAUDE.md`).
- Routing text or code generation through this tool (`CLAUDE.md`).
- Owning the generate, look, revise loop. The calling agent stays in charge of
  it; Imagine renders.
