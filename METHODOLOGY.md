# Methodology

This document describes how the Open Scripture English translation is sourced,
prompted, audited, validated, and materialized. For current progress, inspect
`progress.json`, per-book `book.json` files, and run `scripts/validate.py`;
completion must never be inferred from this document alone.

## 1. Scope and textual targets

- **Canon and versification:** the 66 books of the Protestant Old and New
  Testaments in standard Protestant/KJV versification throughout: 1,189
  chapters, 31,102 verses (23,145 Old Testament; 7,957 New Testament).
- **Unit of work:** a chapter (`books/<NN-book-slug>/<chapter>.md`), translated,
  audited, revised, and validated as a whole so that discourse context and
  verse boundaries are preserved.
- **Output language:** contemporary, clear English for public reading and
  study, governed by the formal-equivalence and reverence rules in Section 4.

## 2. Source selection and license audit

Only public-domain source text is admitted. The pipeline uses three pinned
upstream repositories, each with an explicit license position:

### 2.1 Old Testament: WLC from OpenScriptures `morphhb`

The Hebrew/Aramaic source is the Westminster Leningrad Codex (WLC) as
distributed in the OpenScriptures `morphhb` repository, pinned at commit
`db6c5c9b46b8f39346f10915ddb1a70dcd429901`. The WLC text is public domain. The
`morphhb` distribution additionally contains lemma, morphology, and related
annotations licensed **CC BY 4.0**, not public domain.

Handling: extraction reads the pinned `morphhb` XML and keeps only WLC textual
content. Within each WLC verse, textual content of `<w>` elements (including
nested `<seg>` letters) is retained with `/` morpheme dividers removed;
meaningful punctuation segments (`x-maqqef`, `x-sof-pasuq`, `x-paseq`) are kept,
while editorial markup and other non-KJV notes are omitted. All attributes on
`<w>` (lemma, morph, id, n, type) are ignored. Thus all CC BY 4.0 annotation
content is stripped before serialization and never copied into
`sources/source_text.json`, prompts, outputs, or any redistributed artifact.
No attribution requirement is inherited; provenance is recorded here and in
`sources/upstream_checksums.json` and `sources/README.md`. Slash-delimited
morphemes inside a `<w>` are joined into one word; maqqef is preserved as `־`
while joining adjacent words without a space, and sof pasuq/paseq are kept.
Hebrew word and maqqef units stay intact without splitting artificial verses,
with all grammatical tags and lemmas removed.

**Psalm superscriptions.** The WLC presents psalm superscriptions before the
psalm body; in KJV versification the superscription belongs to verse 1. Mapping
therefore merges it into KJV verse 1 rather than emitting a separate unnumbered
or extra verse, keeping Psalms 1–150 aligned to exact KJV verse counts.

### 2.2 New Testament: `byztxt/byzantine-majority-text` (RP2018-2023)

Primary New Testament Greek source: repository
`byztxt/byzantine-majority-text`, pinned commit
`ec71074459e13b7ef9c3831fcc804d5e364f2dfc`, edition `rp2018-2023`
(Robinson–Pierpont Byzantine Majority Text), licensed **CC0 1.0 Universal /
public domain** (repository LICENSE).

### 2.3 Supplemental New Testament verses: `byztxt/greektext-scrivener`

Repository `byztxt/greektext-scrivener`, pinned commit
`6049a43b135ed870f843b83eb6a04764fc796678`, Scrivener 1894 Textus Receptus,
**Public Domain**. It is used **only** for Luke 17:36, Acts 8:37, Acts 15:34,
and Acts 24:7, each absent/blank in RP2018-2023; no other Scrivener readings are
substituted into the Byzantine text.

### 2.4 Supplemental Old Testament alignment: Ezra 2:66 to Nehemiah 7:68

KJV Nehemiah 7:68 has no directly corresponding separate verse in the WLC
numbering; the parallel Hebrew material is WLC Ezra 2:66. The pipeline uses
the stripped WLC Hebrew of Ezra 2:66 for this alignment, again with all
`morphhb` annotations removed. This is the fifth special verse alignment
alongside the four NT supplements.

### 2.5 KJV versification mapping and contamination control

Source books, chapters, and verses are aligned to the KJV target via
`wlc/VerseMap.xml` (`VerseMap`) together with inline KJV notes in the WLC XML.
For each WLC verse, a partial `!a` mapping is preferred, then the full mapping,
then the verse's own `osisID`; `KJV:` notes inside a WLC verse flush the current
buffer and redirect subsequent text to the noted KJV target, handling split or
joined verses. Inline KJV notes are used only as versification boundary
markers; all other notes are discarded and none is translated. Only the aligned
public-domain source text is sent to the translator. Each output verse also
records provenance (`source_refs`) and the source records the five special
alignments in `special_alignments`.

Zero non-public-domain contamination is a hard requirement: the CC BY 4.0
`morphhb` annotations are stripped, not merely omitted from prompts; no CC
BY-SA, NC, ND, proprietary, or modern copyrighted translation text is used as
a source, reference, prompt exemplar, or audit target (the one
exception is the locally consulted Septuagint described in Section 2.6, which
is a secondary witness only, is never sent to the translator, and is not
redistributed); no Scrivener or Textus
Receptus material is admitted beyond the four listed verses. The final source
is built deterministically from the pinned inputs and verified against the
verse target: all 31,102 KJV verses must resolve to non-empty source text,
with no duplicate keys and no extra verses.

### 2.6 Secondary Old Testament reference: the Septuagint (Swete)

The Hebrew Masoretic text (Westminster Leningrad Codex) remains the **only
primary source** for the Old Testament. The Septuagint (LXX), the ancient Greek
translation of the Hebrew scriptures, may be consulted only as a **secondary
witness**. It was itself translated from older Hebrew sources, and it was a
reference used by the New Testament authors.

The LXX is consulted for two limited purposes:

- to help clarify rare words or difficult passages in the Hebrew;
- to note where the New Testament quotes the LXX rather than the Hebrew.

The translation follows the Hebrew. It never takes LXX additions or omissions
into the English text, and it never follows an LXX reading against the Hebrew
in the translated text. Where the LXX differs, the difference may be noted, but
the English follows the Hebrew.

**Edition and credit.** The LXX text consulted is *The Old Testament in Greek
according to the Septuagint*, edited by Henry Barclay Swete (Cambridge,
1887-1894). The printed edition is in the public domain. The digital text is
the digitization by the Open Greek and Latin Project in First1KGreek, as
prepared in the repository `nathans/lxx-swete`.

**License and redistribution.** The digitized Greek text and its annotations in
`nathans/lxx-swete` are licensed **CC BY-SA 4.0**. That license is not
compatible with this repository's CC0 1.0 Universal dedication, so the LXX
digital text is consulted locally only and is **not redistributed** in this
repository. No LXX text is committed here. The local copy is kept outside the
repository, by convention at `/workspace/reference/lxx-swete/` (data files in
its `data/` directory).

**Lookup helper.** `scripts/lxx_lookup.py` is a small read-only helper. It
prints the Swete Greek for an Old Testament book slug and chapter, with an
optional verse, using this project's KJV versification. It maps to Swete's
numbering where the two differ, for example the LXX Psalm numbering, the
different order of Jeremiah 25-51, Esdras B for Ezra and Nehemiah, and
1-4 Kingdoms for 1-2 Samuel and 1-2 Kings. It reports a clear message instead
of text where a mapping is not reliable. The helper contains no LXX text and
reads only the local data directory. `scripts/lxx_lookup.py --list-books` lists
the supported books, and `--self-test` checks the mapping. Ecclesiastes is not
included in that digitization and cannot be looked up.

## 3. Source acquisition, checksums, and normalization

`scripts/fetch_sources.py` obtains and normalizes the pinned upstream inputs
into `sources/`. It fetches/reuses pinned clones (under `/tmp` or its temporary
cache) at the exact commits above, verifies each upstream file's **SHA-256**
against `sources/upstream_checksums.json` when present (failing on mismatch),
extracts WLC text with annotations stripped, extracts the RP2018-2023 Greek
text and the four permitted Scrivener verses, applies KJV mapping, superscription
merging, and the five special alignments, then writes and checks the
31,102-verse target. Raw upstream XML/CSV/SCV and CC BY material are never
stored in the repository; downstream artifacts are:

- `sources/source_text.json` — normalized, verse-keyed source (`books` with
  `order`, `id`, `name`, `slug`, `testament`, `language`, `chapters`, each verse
  having `verse`, `text`, `source_refs`), plus `special_alignments`.
- `sources/source_summary.json` — generated timestamp, canonical slugs, and
  fixed totals (66 books, 1,189 chapters, 31,102 verses: OT 23,145; NT 7,957).
- `sources/upstream_checksums.json` — pinned upstream commits, files, sizes,
  SHA-256 hashes, roles, and license notes.
- `sources/SHA256SUMS` — `sha256sum`-compatible manifest of workspace artifacts.
- `sources/README.md` — human-readable provenance/license summary.

Checksums are generated from the actual pinned artifacts; no sample checksum
or completion count is hard-coded in this document. `fetch_sources.py` is safe
to re-run when inputs are unchanged, and checksum mismatches are fatal.

## 4. Translation methodology

### 4.1 Model roles and separation of duties

**Translator:** local OpenCode CLI model `opencode/deepseek-v4.1-flash-free`.
**Cross-model auditor:** OpenCode CLI model `openrouter/openrouter/free`. The
auditor must differ from the translator for every audit; an audit record with
identical models is structurally invalid and cannot count toward verification.
Only the local OpenCode CLI is invoked; authentication comes from the user's
existing OpenCode setup, and the repository contains no credentials.

### 4.2 Prompting and translation rules

Translation is direct from the aligned Hebrew/Aramaic or Greek source. The
translation instructions require:

- **Formal equivalence with zero additions/omissions:** preserve every source
  clause, subject, action, image, repetition, and logical connector. Do not
  paraphrase, summarize, expand, explain, or import other translations; no
  clause, phrase, name, number, or qualification may be added or removed.
  Render source ambiguities faithfully without novel content.
- **Reverence and doctrine:** render God, Christ, the Spirit, and sacred matters
  with historic Christian reverence, consistent with historic Christian
  doctrine, with zero blasphemy, irreverence, mockery, or doctrinal innovation.
  Standard divine names are specified: "LORD" for the tetragrammaton YHWH,
  "God" for Elohim/Theos, "Jesus Christ", "Lord" for Adonai/kyrios where
  appropriate, and "Holy Spirit".
- **No commentary or meta-text:** output only translated English scripture. No
  headings, notes, footnotes, explanations, translator prefaces, model chatter,
  apologies, markdown/code fences, brackets around verse numbers, placeholders,
  or source-language quotations may appear in verse text.
- **Clean English, no source-language leakage:** natural, dignified modern
  formal English with consistent terminology, names, and punctuation; no
  Hebrew/Aramaic/Greek script, untranslated words, transliteration notes, or
  technical labels; do not address the reader or mention the process.
- **Required form:** return only one valid JSON object mapping each requested
  verse number (as a string) to its English text, every verse exactly once, no
  extra keys, no fences, and no surrounding text. A Psalm superscription merged
  into a verse is translated within that same verse; text never moves between
  verses.

### 4.3 Chunking

Work is scheduled per chapter. `chunk_verses` splits a chapter at verse
boundaries into chunks of at most 30 verses and at most 4,500 source
characters (never splitting a verse), preserving order. Each chunk is
translated with its verse-range prompt; chunk outputs are reassembled into one
chapter mapping and structurally validated (exact verse set, non-empty,
non-duplicate). Revision re-translates the entire chapter in one call with the
source, previous translation, and auditor report. Chunking never changes the
verse set; the chapter remains the atomic unit for audit and completion.

## 5. Cross-model audit

After a chapter is translated (or revised), the auditor model receives the
aligned source and translation and judges fidelity (meaning, clauses,
connectors, tone, referents; no paraphrase or doctrinal reshaping), zero added
or removed clauses (including unjustified expansion/compression), historic
Christian doctrine and reverence with zero blasphemy, absence of commentary or
meta-text, and readable, complete, correctly versified English.

The auditor must return only one JSON object with keys: `verdict`
(`"pass"|"revise"|"fail"`), booleans `doctrine_ok`, `reverence_ok`,
`completeness_ok`, `additions_removals`, arrays `verse_issues` (each object
with `verse`, `severity` in `critical|major|minor`, `issue`, `suggested_fix`)
and `chapter_issues`, and `summary`. A pass requires `verdict == "pass"`, the
first three booleans true, `additions_removals == false`, and no critical or
major issue in either array; minor issues alone do not block. Missing or extra
clauses are major/critical; blasphemy, doctrinal error, or missing/extra verses
are critical.

Audit state under `.state/audits/<slug>/<chapter>.json` records `book`,
`chapter`, `translator_model`, `auditor_model`, `translation_sha256`,
`verdict`, `flags`, `issues`, `summary`, `raw_audit`, `attempts` (revision,
hash, models, flags, issues, passing/blocking status), `revision_cycles`, and
prompt version/hash. Model identity and audited translation hash must exactly
match translation state.

### 5.1 Revision loop

- A passing audit (all criteria satisfied) makes the audited translation
  eligible for chapter verification together with structural validation.
- A failed audit sends targeted findings back to the translator for revision.
- The pipeline performs **up to 3 revision cycles** per chapter attempt. Each
  revision produces a new translation version that must pass structural
  validation and a fresh cross-model audit; an old passing audit never carries
  over to revised text.
- If a chapter still fails after the allowed revision cycles, the chapter is
  not marked complete/verified. It remains outstanding/invalid in state and is
  reported by `status`/`validate-state`, with failures logged to
  `logs/pipeline.log`.

## 6. Structural validation

`scripts/validate.py` (and the pipeline's own pre-acceptance checks) enforce
machine-checkable invariants independently of the semantic audit:

- **Exact verse set:** each chapter contains exactly the KJV verse keys for
  that chapter, in order, with no missing, extra, or renumbered verses; each
  book has the expected chapter set and each of the 66 books is accounted for.
- **Non-empty, non-duplicate verses:** every verse has non-empty content and
  no verse is duplicated, blank, or merely a placeholder.
- **No source-language leakage:** final English verse text contains no Hebrew
  or Greek script, untranslated source terms, or source-language artifacts.
- **No chatter:** no model meta-commentary, explanation, code fences, audit
  output, or non-scripture prose.
- **Hashes:** recorded hashes of source, translation, and audit artifacts match
  the actual materialized files and state, detecting edits or stale state.
- **Model separation:** translator and auditor model IDs are present and
  differ for every accepted audit.
- **State/output agreement:** a completion flag is valid only if the
  materialized chapter and book files exist, parse, and match the validated,
  audited content hashes.

`scripts/validate.py` performs repository-wide checks over all 66 books and
can be run independently of the pipeline. `scripts/pipeline.py validate-state`
checks the internal state and materialized outputs for consistency, while
`verify-existing` re-runs structural verification over outputs already on disk
without launching new translation work.

## 7. Resumability, atomicity, and concurrency

- **Durable state and atomic writes:** translation and audit state live in
  `.state/translations/` and `.state/audits/`; results materialize under
  `books/`. State is the scheduling source of truth. State and output files
  are written to a temp file in the same directory and atomically renamed, so
  partial JSON/Markdown is never mistaken for completed work; a crash leaves
  prior state intact or the chapter outstanding.
- **Idempotent resume:** `run` skips verified chapters unless `--force` is
  given, retries outstanding/failed chapters from durable state, exits after
  one pass with `--once`, accepts book/chapter filters without invalidating
  other state, and stops continuous mode after `--idle-rounds` no-progress
  rounds.
- **Parallel workers:** independent chapters can be processed by multiple
  workers. File locking/atomic replace and per-chapter state keys prevent two
  workers from corrupting each other's artifacts.
- **Global rate limiting:** model calls share a thread-safe `RateLimiter` with
  global cooldown and per-model minimum interval (default 0.5s). Rate-limit or
  timeout signals trigger exponential shared cooldown from `--cooldown-base`
  (default 15s, capped at 300s); other errors use exponential retry backoff
  with jitter, up to `--retry-max` transport attempts (default 8) within
  `--timeout` (translation, 180s) or `--audit-timeout` (240s). Exhausted retries
  leave the chapter pending for a later resume (`--min-interval`,
  `--max-structural-retries` also tune behavior; continuous rounds sleep
  `--round-sleep` and stop after `--idle-rounds` no-progress rounds).
- **Logging:** scheduler, fetch, validation, retry, and audit decisions are
  appended to `logs/pipeline.log`.

## 8. Materialized outputs and completion semantics

- `books/<NN-book-slug>/<chapter>.md`: the translated chapter, verse-keyed by
  KJV numbering; `books/<NN-book-slug>/book.json`: per-book metadata, chapter
  inventory, and per-chapter verification status.
- `progress.json`: aggregate counts/status derived from state and outputs. It
  may report pending/running/failed chapters and partial progress, but a book
  is marked complete/verified only when **every** chapter passes 100%
  structural validation and cross-model verification, with valid hashes and
  model separation.
- `sources/source_text.json`: normalized public-domain source text (the
  translation input). `.state/translations/` and `.state/audits/` are working
  state, not substitute deliverables.

**Verification completeness conditions.** The project is complete only if:

1. `progress.json` reports status `"complete"` (not merely a high count);
2. all 66 books, 1,189 chapters, and 31,102 verses are materialized under
   `books/` and marked complete/verified;
3. every chapter has a passing cross-model audit by a model different from its
   translator, after no unresolved revision findings, and passes structural
   validation (exact verse set, non-empty/non-duplicate, no leakage/chatter);
4. recorded SHA-256 hashes and model-role checks match materialized files; and
5. `scripts/validate.py` exits successfully.

If any condition is unmet, the project must be described as incomplete or in
progress. No progress number should be inferred from this document.

## 9. Reproducibility, configuration, and commands

The documented workflow is:

```bash
python3 scripts/fetch_sources.py
python3 scripts/pipeline.py run --workers 4
python3 scripts/pipeline.py status
python3 scripts/pipeline.py verify-existing
python3 scripts/pipeline.py validate-state
python3 scripts/validate.py
```

`run` flags: `--root`, `--source`, `--workers`, `--books`, `--chapters`,
`--max-chapters`, `--force`, `--once`, `--translator-model`,
`--auditor-model`, `--timeout`, `--audit-timeout`, `--retry-max`,
`--idle-rounds`, `--min-interval`, `--cooldown-base`, `--round-sleep`, and
`--max-structural-retries`; `status`, `verify-existing`, and `validate-state`
accept `--root` and `--source`. Environment variables: `T189_ROOT`,
`T189_WORKERS` (when `--workers` is omitted; default 6), and
`SOURCE_GENERATED_AT` for `fetch_sources.py`. Defaults are
`sources/source_text.json` and the model pair
`opencode/deepseek-v4.1-flash-free` (translator) /
`openrouter/openrouter/free` (auditor); changing models is allowed only while
the roles remain distinct. `scripts/validate.py` accepts `--root`,
`--allow-incomplete`, `--json`, and `--quiet`; strict mode exits nonzero
unless all 66 books pass, while `--allow-incomplete` checks present artifacts
without requiring completion.

## 10. Limitations and attestation

- **AI-produced translation:** every chapter is generated by language models
  and checked by another language model plus deterministic validators. Neither
  process is equivalent to human scholarly translation, ecclesial review, or
  textual criticism. Errors in fidelity, English style, consistency, or
  doctrinal nuance may remain despite passing checks, and a cross-model audit
  can miss defects that a human Hebraist/Greek scholar would revise.
- **Source limitations:** the project translates the public-domain WLC and
  RP2018-2023 (plus the four Scrivener verses) as specified, not an eclectic
  critical text; versification follows KJV, including the stated special
  alignments. It does not reproduce the textual apparatus or marginal notes of
  those editions.
- **No substitute for established translations:** this text is offered for
  study, experimentation, and public-domain use. It should not be treated as
  authoritative for doctrine, liturgy, or pastoral care without human
  scholarly and ecclesiastical review.
- **Attestation:** the project claims only what its state and validator can
  demonstrate at a given commit: which chapters were translated, by which
  models, under which audits, and whether they passed the documented checks.
  Anyone using the text is encouraged to verify `progress.json`, inspect the
  audits, and seek qualified human review.
