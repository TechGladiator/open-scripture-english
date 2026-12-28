# Open Scripture English

An open-source, public-domain (CC0 1.0 Universal) English translation of the
entire 66-book Bible, translated directly from public-domain Hebrew/Aramaic and
Koine Greek source texts by an automated, resumable, rate-limit-aware Python
pipeline. The translation is produced chapter by chapter, structurally
validated, and checked by a second, different model (cross-model audit) before
any chapter is accepted.

> **Status: in progress.** Translation and verification are resumable and may
> still be running or incomplete. Do not assume that every book is finished.
> A run is complete only when `progress.json` reports status `"complete"` and
> `scripts/validate.py` passes. The documentation below describes the intended
> system and outputs; consult the live state files for the current position.

## What this project is

- A fresh English translation of all 66 books, 1,189 chapters, and 31,102
  verses (Old Testament: 23,145 verses; New Testament: 7,957 verses) in standard
  Protestant/KJV versification.
- Translated from original-language texts only, not from an existing English
  translation.
- Generated with local OpenCode CLI models through a scripted pipeline, with a
  separate cross-model auditor checking fidelity, completeness, reverence, and
  freedom from commentary or meta-text.
- Released into the public domain under **CC0 1.0 Universal** (`LICENSE`); no
  other license applies to this project's text, scripts, or documentation.

**Honest caveat:** This is an AI-produced translation. It is offered as an
open, reproducible public-domain text and study resource, not as a substitute
for established translations or scholarly editions. It has not been reviewed
verse-by-verse by human biblical scholars or reviewed by a ecclesiastical body.
Human scholarly review, editorial correction, and pastoral discernment are
strongly advised before liturgical, doctrinal, or publication use.

## Deliverable layout

```text
LICENSE                       Full CC0 1.0 Universal legal text
README.md                     Project overview and usage
METHODOLOGY.md                Source, prompt, audit, validation, and state details
progress.json                 Overall and per-book progress and completion status
books/<NN-book-slug>/         One directory per book, e.g. books/01-genesis/
  <chapter>.md                Finished chapter text (one file per chapter)
  book.json                   Per-book metadata and chapter status
sources/
  source_text.json            Normalized verse-keyed source text used by pipeline
  source_summary.json         Canonical book/slug/order and total counts
  upstream_checksums.json     Pinned upstream commits, files, SHA-256, licenses
  SHA256SUMS                  Checksum manifest for workspace artifacts
  README.md                   Source provenance and license notes
scripts/
  fetch_sources.py            Fetch and normalize public-domain source texts
  opencode_client.py          Local OpenCode CLI wrapper, retries, rate limiter
  pipeline.py                 Translation, auditing, revision, and state manager
  validate.py                 Standalone repository/output validator
.state/
  translations/               Per-chapter translation state (JSON)
  audits/                     Per-chapter audit verdicts/state (JSON)
  locks/, llm_sandbox/        Lock files and model-call working directory
logs/
  pipeline.log                Append-only pipeline log
```

Chapter Markdown uses a `# Book N` heading followed by verses rendered as
`**N** text`. Verse numbering follows KJV chapters and verses. State
directories (`.state/`) are internal working data, not alternative outputs.

## Source provenance and licensing

Only public-domain textual sources are used. A source that carries a
permissive but attribution-licensed annotation layer is handled by stripping
that layer before use.

| Source | Use | License / handling |
| --- | --- | --- |
| OpenScriptures `morphhb` (Westminster Leningrad Codex, WLC), pinned commit `db6c5c9b46b8f39346f10915ddb1a70dcd429901` | Hebrew/Aramaic Old Testament text | The WLC text itself is Public Domain. `morphhb` lemma and morphology annotations are CC BY 4.0; those annotations are **stripped and never redistributed**. Only stripped WLC text is used. |
| `byztxt/byzantine-majority-text`, commit `ec71074459e13b7ef9c3831fcc804d5e364f2dfc`, edition `rp2018-2023` | Koine Greek New Testament text | Released under CC0 1.0 / public domain. |
| `byztxt/greektext-scrivener`, commit `6049a43b135ed870f843b83eb6a04764fc796678` | Supplemental Greek for four New Testament verses missing/blank in RP2018-2023: Luke 17:36, Acts 8:37, Acts 15:34, Acts 24:7 | Public Domain (Scrivener 1894 Textus Receptus); used only for those four verses. |

The extraction process discards all CC BY-only annotations and any
non-public-domain material; no CC BY-SA, NC, ND, or other non-public-domain
text is incorporated. See `METHODOLOGY.md` for the full extraction, mapping,
checksum, and contamination-control procedure. SHA-256 checksums for upstream
files and workspace artifacts are recorded in `sources/upstream_checksums.json`
and `sources/SHA256SUMS` and checked by `validate.py`; do not assume a snapshot
is trustworthy without those checks.

## Special verse alignments

The pipeline uses standard Protestant/KJV versification (66 books, 1,189
chapters, 31,102 verses). **Psalm superscriptions** are merged into KJV verse 1
of the psalm rather than treated as separate unnumbered verses. Five special
verse alignments are handled explicitly:

1. **Luke 17:36** — supplied from Scrivener 1894 TR (public domain), because the
   verse is absent/blank in RP2018-2023.
2. **Acts 8:37** — supplied from Scrivener 1894 TR (public domain).
3. **Acts 15:34** — supplied from Scrivener 1894 TR (public domain).
4. **Acts 24:7** — supplied from Scrivener 1894 TR (public domain).
5. **Nehemiah 7:68** — KJV's Nehemiah 7:68 corresponds to Ezra 2:66 in the WLC
   Hebrew; stripped WLC Hebrew of Ezra 2:66 is aligned here because the verse
   is absent as a separate verse in the WLC numbering.

KJV versification itself is aligned using a verse map together with inline KJV
notes, so textual variants and numbering differences are not silently merged
or dropped. Additional details are in `METHODOLOGY.md`.

## Requirements and setup

- Python 3 (the scripts use only the standard library).
- `git` and network access for `scripts/fetch_sources.py` to clone pinned
  upstreams, unless pinned clones under `/tmp` are already present.
- An existing, configured local **OpenCode CLI** with access to the two
  configured models:
  - translator: `opencode/deepseek-v4.1-flash-free`
  - cross-model auditor: `openrouter/openrouter/free`

No API keys, credentials, or secrets are stored in this repository, and none
need to be supplied to the scripts directly. Authentication is whatever the
user's existing OpenCode CLI setup already provides. The two model roles must
remain distinct: an audit is valid only when the auditor model differs from the
translator model.

## Exact reproduction and run commands

Run all commands from the repository root. `pipeline.py` defaults to `run` when
no subcommand is given. Use `--help` on each script for the full option list.

Fetch, checksum, extract, and normalize sources (safe to re-run; pinned commits
and existing hashes are verified; `SOURCE_GENERATED_AT` may set the timestamp):

```bash
python3 scripts/fetch_sources.py
```

Run, inspect, and verify the pipeline:

```bash
# Run translation/audit/validation workers until idle or complete (default: 6 workers)
python3 scripts/pipeline.py run --workers 4

# Show current progress from progress.json and state
python3 scripts/pipeline.py status

# Re-hash/verify existing state and re-materialize outputs (no model calls)
python3 scripts/pipeline.py verify-existing

# Check state/output consistency and hashes (exit 1 on inconsistency)
python3 scripts/pipeline.py validate-state

# Standalone full repository/output validation (strict by default)
python3 scripts/validate.py
python3 scripts/validate.py --allow-incomplete   # partial-work check
```

Useful run variations:

```bash
# Limit to one book/chapter (or use --max-chapters N)
python3 scripts/pipeline.py run --books genesis --chapters 1

# Single pass only (no continuous retry rounds)
python3 scripts/pipeline.py run --once

# Ignore existing verified state and regenerate selected chapters (deliberate use)
python3 scripts/pipeline.py run --force

# Tune concurrency, models, timeouts, retries, and pacing
python3 scripts/pipeline.py run --workers 8 \
  --translator-model opencode/deepseek-v4.1-flash-free \
  --auditor-model openrouter/openrouter/free \
  --timeout 300 --audit-timeout 360 --retry-max 5 \
  --idle-rounds 3 --min-interval 1 --cooldown-base 20
```

### Configuration flags and environment

`run` accepts the flags below; `status`, `verify-existing`, and `validate-state`
accept the common `--root` and `--source` flags. Environment variables:
`T189_ROOT` (default repository root), `T189_WORKERS` (used when `--workers` is
omitted), and `SOURCE_GENERATED_AT` for `fetch_sources.py`.

| Setting | Flag / environment | Meaning |
| --- | --- | --- |
| Root | `--root`, `T189_ROOT` | Repository root (default: parent of `scripts/`). |
| Source | `--source` | Normalized source JSON (default `<root>/sources/source_text.json`). |
| Workers | `--workers`, `T189_WORKERS` | Parallel chapter workers (default 6). |
| Models | `--translator-model`, `--auditor-model` | Translator and cross-model auditor IDs; they must differ. |
| Filters | `--books`, `--chapters`, `--max-chapters` | Book slugs/ids (repeatable, comma-separated), chapter numbers/ranges (e.g. `1-3`), and an invocation-wide chapter cap. |
| Force / once | `--force`, `--once` | Regenerate even verified chapters; do one pass instead of continuous rounds. |
| Timeouts | `--timeout`, `--audit-timeout` | Translation/revision and audit subprocess timeouts in seconds (defaults 180 and 240). |
| Retries | `--retry-max`, `--max-structural-retries` | Transport attempts per model call (default 8); structural rejection retries per chunk/chapter (default 3). |
| Idle rounds | `--idle-rounds`, `--round-sleep` | Stop continuous mode after this many no-progress rounds (default 2); sleep between rounds (default 15s). |
| Rate limiting | `--min-interval`, `--cooldown-base` | Minimum seconds between calls per model (default 0.5); shared base cooldown after rate-limit signals (exponential, capped at 300s). |

## Resumability, concurrency, and rate limits

- Every chapter is a unit of work with durable state under
  `.state/translations/` and `.state/audits/`; completed chapters are not
  retranslated unless `--force` is used or validation invalidates them.
- State and output writes are atomic (write-then-rename style), so an
  interrupted run does not leave half-written chapter files that appear valid.
- Multiple workers may run in parallel. A shared rate-limit mechanism enforces
  a global cooldown/backoff when a model provider signals throttling or
  transient failure, so workers do not spin or hammer the endpoint.
- Re-running `run`, `verify-existing`, and `validate-state` is idempotent for
  already-valid work. `progress.json` and per-book `book.json` are updated from
  durable state and materialized outputs.
- A book is marked complete/verified only when every chapter in it passes both
  100% structural validation and cross-model audit (including any required
  revision cycles). The project is complete only when every book reaches that
  condition and `progress.json` reports status `"complete"` with a passing
  `validate.py` run.

## Verification protocol summary

Each chapter must pass:

1. **Structural validation** — exact KJV verse set, non-empty and
   non-duplicate verses, no Hebrew/Greek source-language leakage, no chatter or
   model meta-commentary, and correct structure/Markdown framing.
2. **Cross-model audit** — a different model judges fidelity to the source,
   zero added or removed clauses, historic Christian doctrine and reverence
   (zero blasphemy), and absence of commentary/meta-text.
3. **Revision loop** — failed audits trigger revision; up to 3 revision cycles
   are attempted before the chapter is held back from completion.
4. **Hash and state checks** — source/output hashes and model role separation
   are checked, and state must match materialized outputs.

Detailed prompts/rules, audit criteria, and validator checks are specified in
`METHODOLOGY.md`.

## License

The translation text, source-extraction scripts, pipeline, documentation, and
all original material in this repository are dedicated to the public domain
under **CC0 1.0 Universal**. See `LICENSE` for the full legal text. No other
license is granted or implied. Upstream public-domain sources remain public
domain; CC BY 4.0 annotations from `morphhb` are not redistributed.

## Contributing and review

Because this is an AI-produced text, corrections should be evidence-based and
traceable to the source languages and the documented public-domain source
editions. Please open an issue or patch with the book, chapter, and verse, the
current rendering, the proposed rendering, and the grammatical/textual reason.
Human scholarly review is welcome and encouraged.

## Contributing and workflow

Changes reach `main` through pull requests. The `main` branch enforces a linear history, so pull requests are merged with rebase or squash merges rather than merge commits.
