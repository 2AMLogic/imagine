# Work Log

Chronological record of merged PRs and closed issues, maintained by the Guide role.

## Entries

### 2026-12-30

- **PR #115**: Use the README contract for CLI sidecar schema checks
- **Issue #107** (closed): Remove duplicate schema lists from CLI output tests

### 2026-12-29

- **PR #108**: Respect EXIF orientation when fitting photos
- **PR #113**: fix: report a cut-off or non-JSON provider reply instead of a traceback
- **PR #112**: fix: check the output path is writable before paying for an image
- **Issue #106** (closed): Respect photo orientation when fit resizes an image
- **Issue #111** (closed): Handle a cut-off or non-JSON provider reply instead of ending in a traceback
- **Issue #110** (closed): Check that the output path is writable before paying for an image

### 2026-12-25

- **PR #102**: fix: keep the images already written when a later --n call fails
- **PR #104**: fix: never overwrite a file under a corrected output name
- **PR #103**: fix: keep the prompt and model when fit runs on a fit output
- **PR #101**: fix: leave the destination unchanged when fit cannot meet --max-kb
- **Issue #97** (closed): Keep the images already returned when a later call in a --n batch fails
- **Issue #96** (closed): Do not overwrite the source image when the output extension is corrected to match the provider's format
- **Issue #99** (closed): Keep the prompt and model when fit runs on an image that fit already produced
- **Issue #98** (closed): Leave the destination unchanged when fit cannot meet --max-kb: an in-place fit destroys the source

### 2026-12-24

- **PR #94**: chore(release): prepare 0.2.0 — changelog entries, VERSION bump, changelog/version test
- **Issue #93** (closed): Prepare the 0.2.0 release: complete the changelog, bump VERSION and test that they agree

### 2026-12-20

- **PR #89**: docs: document the gen/edit/fit sidecar schema and pin it with a test
- **Issue #88** (closed): Document complete gen/edit/fit sidecar schema in README and pin with a contract sync test

### 2026-12-19

- **PR #86**: fix: validate --n, --size, --max-kb up front; fit creates output dirs
- **Issue #85** (closed): Validate --n, --size, and --max-kb bounds up front and create missing output directories in fit

### 2026-12-07

- **PR #81**: chore: run pytest in CI on pull requests and pushes to main
- **PR #79**: docs: drop the hand-pinned status snapshot from ROADMAP.md
- **PR #78**: refactor: encode each Cloudflare JSON reference once
- **PR #76**: fix: record only the copied command files in install metadata
- **PR #72**: perf: stream SHA-256 digests in imagine fit without whole-file reads
- **PR #71**: refactor: share one sidecar path rule and writer for gen, edit, fit
- **PR #67**: refactor: gen/edit now reuse doctor's Gemini missing-key hint
- **Issue #77** (closed): No CI test workflow: a green PR means CodeQL passed, not that the suite did
- **Issue #75** (closed): Encode each Cloudflare JSON reference once
- **Issue #74** (closed): Derive installer command metadata from the copy list
- **Issue #70** (closed): Stream SHA-256 hashing for imagine fit
- **Issue #69** (closed): Share one sidecar path rule and JSON writer across gen, edit and fit
- **Issue #66** (closed): Deduplicate the Gemini credentials-missing hint: doctor and gen/edit each keep their own copy
- **Issue #65** (closed): Remove the hand-pinned status snapshot from ROADMAP.md: WORK_LOG.md and WORK_PLAN.md already carry it
- **Issue #64** (closed): Exercise gen/edit test cases through the CLI parser
- **Issue #47** (closed): ROADMAP.md 'Where it stands' is stale: says all three files 'say 0.1.0' after #28 removed two of the literals
- **Issue #28** (closed): Collapse the three hand-maintained version literals to one source of truth
- **PR #68**: test: run gen and edit cases through the CLI argument parser
- **PR #34**: build: derive version from VERSION instead of duplicated literals

### 2026-11-18

- **Issue #33** (closed): fit: confirm the actual letterbox colour magick renders for an alpha-less destination

### 2026-11-17

- **PR #53**: fix(tests): point in-place fit tests at conftest fit_calls/fitted_png fixtures
- **Issue #52** (closed): tests/test_cli_output.py: two in-place fit tests error on main — fake_fit fixture undefined
- **PR #45**: fix: letterbox avif/tif/tiff onto transparency in contain fit
- **Issue #42** (closed): fit: _ALPHA_OK omits alpha-capable .avif/.gif/.tif, so contain now flattens their source transparency

### 2026-11-16

- **PR #44**: fix: hash fit source before fit_image writes dest
- **Issue #37** (closed): fit: in-place fit (-o pointing at the source) records a self-referential source_sha256
- **PR #17**: docs: roadmap as of 2026-11-13
- **PR #46**: tests: hoist duplicated cli.fit_image double into shared conftest fixtures
- **Issue #43** (closed): tests: hoist the duplicated cli.fit_image double into a shared conftest fixture
- **PR #36**: fix: print --json records to stdout; stderr stays diagnostics-only
- **Issue #31** (closed): gen/edit: --json payload and applicability notes share stderr, so json.loads(stderr) breaks
- **PR #41**: tests: cover cmd_fit's default destination name and flag passthrough
- **Issue #30** (closed): tests: cover cmd_fit's default destination name (<stem>-fit.png)
- **PR #39**: fix: note --cf-account as ignored on Gemini models
- **Issue #26** (closed): gen/edit: --cf-account is silently ignored on a Gemini model
- **PR #38**: fix: flatten source alpha explicitly in contain's alpha-less letterbox (partial; Issue #33 stays open for an attended render probe)

### 2026-11-15

- **PR #35**: feat: write a provenance sidecar for fit output
- **PR #29**: fix: stop fit writing PNG bytes under a non-PNG name; add postprocess tests
- **PR #27**: fix: give gen/edit the same Cloudflare account-selection guidance as doctor
- **Issue #22** (closed): Deduplicate the Cloudflare credentials-missing hint: gen still prints the pre-#4 message
- **Issue #21** (closed): fit: write a provenance sidecar for the fitted image
- **Issue #20** (closed): fit: stop writing PNG bytes under a non-PNG name, and add tests for postprocess
- **PR #25**: feat: note on stderr when --param or --size does not apply to the provider
- **Issue #18** (closed): gen/edit: print a note when --param or --size does not apply to the selected provider

### 2026-11-14

- **PR #24**: feat: record --param values as `params` in gen/edit provenance
- **Issue #19** (closed): gen/edit: record --param values in the provenance sidecar

### 2026-11-05

- **PR #14**: docs: document opaque output and add full-bleed-then-mask transparency recipe
- **PR #13**: feat: retry transient provider errors with bounded backoff
- **PR #12**: feat: write install metadata and gitignored sidecar from install.sh
- **PR #11**: fix: doctor reports NEEDS ACCOUNT when workers-ai.env exists but no account selected
- **PR #10**: fix: write generated images under the extension their bytes require
- **PR #9**: fix: send multipart/form-data for FLUX.2 Cloudflare models
- **Issue #6** (closed): install.sh: ship install-metadata.json + local-source sidecar so imagine participates in tool discovery/update
- **Issue #5** (closed): gen: -o out.png writes provider bytes verbatim, so a .png file can contain JPEG (and the sidecar does not record the real format)
- **Issue #4** (closed): doctor: reports cloudflare MISSING when a valid workers-ai.env exists but no account is selected
- **Issue #3** (closed): gen: flux-2-dev fails with Cloudflare 400 — model requires a multipart body the CLI never sends
- **Issue #2** (closed): gen: retry transient provider errors (Gemini 503 UNAVAILABLE) instead of failing with exit 1
- **Issue #1** (closed): gen: "transparent background" prompts return baked-in checkerboard, not real alpha

### 2026-11-04

- **PR #8**: Install Loom ahead of fleet admission, with a provider-credential rule
