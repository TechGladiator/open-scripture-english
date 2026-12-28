# Original-Language Source Texts (T-189)

This directory contains the canonical, normalized original-language Bible source
text for the project: **66 books, 1,189 chapters, 31,102 verses** in standard
Protestant/KJV versification (Old Testament: 39 books, 929 chapters, 23,145
verses; New Testament: 27 books, 260 chapters, 7,957 verses).

Every verse carries Unicode original-language text and explicit source
references. The text is **public-domain only**. No CC BY 4.0 annotations, raw
upstream repositories, commentary, or non-public-domain material are stored in
this directory.

## Files in `sources/`

| File | Purpose |
| --- | --- |
| `source_text.json` | Canonical source text (schema version 1): 66 books, chapters, verses, `source_refs`, and `special_alignments`. |
| `source_summary.json` | Machine-readable totals, per-book/chapter verse counts, special-alignments summary, and `license_audit`. |
| `upstream_checksums.json` | Pinned URL, commit, path, SHA-256, size, role, and license label for every upstream file used (76 files, including license/provenance evidence). |
| `README.md` | This provenance, license, extraction, and verification document. |
| `SHA256SUMS` | SHA-256 checksums for derived files (`scripts/fetch_sources.py`, `sources/README.md`, `sources/source_summary.json`, `sources/source_text.json`, `sources/upstream_checksums.json`). |

No raw upstream XML, CSV, SCV, or other source-repository files are present in
`sources/`; upstream files are read only from temporary clones under `/tmp` by
`scripts/fetch_sources.py`.

## Pinned upstreams and license verification

| Key | Upstream | Pinned commit | Files used | Verified license |
| --- | --- | --- | --- | --- |
| `morphhb` | [OpenScriptures/morphhb](https://github.com/OpenScriptures/morphhb) | `db6c5c9b46b8f39346f10915ddb1a70dcd429901` | `wlc/*.xml` (39 books), `wlc/VerseMap.xml`; `LICENSE.md`, `README.md` for evidence | **WLC Hebrew/Aramaic text: Public Domain.** OSHB lemma/morphology annotations: CC BY 4.0 (stripped, not redistributed). |
| `byz` | [byztxt/byzantine-majority-text](https://github.com/byztxt/byzantine-majority-text) | `ec71074459e13b7ef9c3831fcc804d5e364f2dfc` | Edition `rp2018-2023`, `editions/rp2018-2023/csv/accented/no-variants/*.csv` (27 canonical NT books only); `LICENSE`, `README.md`, edition `README.md`, `manifest.json` for evidence | **CC0 1.0 Universal / Public Domain.** |
| `scriv` | [byztxt/greektext-scrivener](https://github.com/byztxt/greektext-scrivener) | `6049a43b135ed870f843b83eb6a04764fc796678` | `textonly/LU.SCV`, `textonly/AC.SCV` (exactly 4 supplemental verses); `README.md` for evidence | **Public Domain. Copy freely.** |

Per-file SHA-256 hashes and sizes are recorded in `upstream_checksums.json`.
License-evidence hashes:

- morphhb `LICENSE.md`: `9bf4a2890c25372e4c1dc750d550bfb4eacfbfcb63c53123b0628159370d1878`
- morphhb `README.md`: `4a9e90f33e13d1330c9fcdbadf30f443611a250b77e9efb8651360610af0fa17`
- byz `LICENSE`: `fdffef129e576b7ced7ebcbf4af010765e61a59066c378d19388208eab633d24`
- byz `README.md`: `fd2e30f3885c022efe98b51f61c7c2546ebcd41a682c0ab0fc7aaf5716a78a9a`
- scriv `README.md`: `39c1b87ce9202089b240da16d7b83f214aab3ca7f736ee7e69c99e89454d7ecc`

### 1. OpenScriptures/morphhb — WLC text only (CC BY 4.0 annotations stripped)

License findings verified in the pinned files:

- `LICENSE.md` states: "This work is based on *The Westminster Leningrad Codex*,
  which is in the public domain." The project's own work is licensed CC BY 4.0,
  with the requested attribution: *"Original work of the Open Scriptures Hebrew
  Bible available at https://github.com/openscriptures/morphhb"*.
- `README.md` states: "Lemma and morphology data are licensed under a Creative
  Commons Attribution 4.0 International license. ... The text of the WLC remains
  in the Public Domain."
- The OSIS header in each `wlc/*.xml` declares `<work osisWork="WLC">` with
  `<rights>Public Domain</rights>`.

**CC-BY stripping statement.** The upstream morphhb XML combines public-domain
WLC text with CC BY 4.0 lemma/morphology annotations. To prevent CC-BY
contamination, the script downloads/reads the pinned morphhb files only under
`/tmp` and extracts **only the textual content of `<w>` elements** plus
meaningful WLC punctuation (`<seg>` types `x-maqqef`, `x-sof-pasuq`, `x-paseq`).
Every word attribute (`lemma`, `morph`, `id`, `n`, `type`) is discarded, all
non-KJV `<note>` elements (editorial apparatus, variant/qere notes, exegesis,
alternatives) are discarded, and `/` morpheme dividers inside `<w>` are removed.
Raw morphhb XML and OSHB lemma/morphology annotations are **not copied into or
redistributed from this workspace**. Only the resulting stripped WLC text (as
derived JSON) is stored. Attribution to the Open Scriptures Hebrew Bible
project and the Westminster Leningrad Codex is given in acknowledgment even
though the CC BY annotations themselves are not redistributed.

### 2. byztxt/byzantine-majority-text — RP `rp2018-2023` (CC0 1.0)

- `LICENSE` begins: **"THIS REPOSITORY, INCLUDING CODE AND TEXTUAL CONTENTS, IS
  IN THE PUBLIC DOMAIN."** and contains the full Creative Commons CC0 1.0
  Universal legal code.
- `README.md` "Copyright" section states: "All the code and text contained in
  this folder is in the Public Domain."
- Used: `editions/rp2018-2023/csv/accented/no-variants/*.csv` for the 27
  canonical New Testament books only. The auxiliary files `PA.csv` and
  `ACT24.csv` are **deliberately ignored** (not canonical books).
- The edition `README.md` and `manifest.json` document that
  Luke 17:36, Acts 8:37, Acts 15:34, and Acts 24:7 are not part of the Byzantine
  tradition and are emitted as explicit blank CSV rows. Those four rows are the
  only blanks in the 27 canonical CSV files, and they are replaced from the
  public-domain Scrivener supplement described below.

### 3. byztxt/greektext-scrivener — Scrivener 1894 TR supplement (Public Domain)

- `README.md` states: **"Public Domain. Copy freely."**
- Used: `textonly/LU.SCV` and `textonly/AC.SCV` for **exactly four KJV verses**
  absent/blank in RP Byzantine: Luke 17:36; Acts 8:37; Acts 15:34; Acts 24:7.
- These SCV files are accentless Beta Code. The convention observed in the
  pinned files is `q` = ψ, `y` = θ, `v` = final sigma (ς), alongside the usual
  Greek letter mappings. `scripts/fetch_sources.py` parses the verse lines,
  decodes them letter-by-letter to Unicode Greek, and emits a standard accented
  Unicode Greek rendering for the four verses. The script asserts that the
  accented text has exactly the same Greek letter skeleton as the decoded SCV
  text (ignoring accents/punctuation and normalizing final sigma).

## Canonical order, slugs, and languages

Book order is the standard 39 OT + 27 NT Protestant canon. Slugs are exactly
`NN-<id>` in canonical order, and each book's `id` is the slug without the
leading `NN-`. `language` is `Hebrew` for OT books except Daniel, Ezra, and
Jeremiah (`Hebrew/Aramaic`), and `Koine Greek` for all 27 NT books.

## Extraction and versification mapping rules

### Old Testament (WLC via morphhb)

1. Parse each `wlc/<Book>.xml` OSIS file in `/tmp`; never copy the raw XML.
   Do not apply NFC normalization (the upstream README warns against NFC for
   WLC Hebrew); preserve upstream Hebrew Unicode code points and pointing.
2. In document order, keep only direct `<w>` textual content (removing `/`
   morpheme dividers) and meaningful punctuation `<seg>` elements:
   - `x-maqqef` (`־`) attaches to the preceding word and to the following word
     with **no spaces** (`עַל־פְּנֵי`).
   - `x-sof-pasuq` (`׃`) attaches directly to the preceding word.
   - `x-paseq` (`׀`) is kept as a space-separated punctuation token.
   - `x-samekh` (`ס`), `x-pe` (`פ`), `x-reversednun` (`׆`), and formatting
     markup (`x-large`, `x-small`, `x-suspended`) are omitted as markup; where
     those formatting `<seg>` elements are nested inside a `<w>`, the letters
     they carry are preserved because the whole `<w>` textual content is read.
   - All non-KJV `<note>` elements are omitted completely (including
     `type="variant"` qere readings; a ketiv `<w type="x-ketiv">` outside a
     note is retained as WLC text).
3. Target KJV verse resolution for each WLC verse, using both
   `wlc/VerseMap.xml` (1,971 full mappings and 7 partial mappings) and inline
   `<note>KJV:REF</note>` boundary markers:
   - The initial chunk of a WLC verse maps to the partial mapping `oid!a` if
     present, otherwise to the VerseMap full mapping for `oid`, otherwise to
     its own `oid` (e.g. `Gen.1.1`).
   - Every `<note>KJV:REF</note>` flushes the current chunk to the current
     target, then switches the target to `REF` with any `!a`/`!b` suffix
     stripped.
   - Chunks are appended in WLC order. Text chunks contributing to one KJV verse
     are joined with a single space. Contributing WLC OSIS verse IDs become
     `WLC <osisID>` entries in `source_refs`, deduplicated while preserving
     order.
4. Partial mappings in the pinned `VerseMap.xml`:
   `1Kgs.18.34!a -> 1Kgs.18.33!b`, `1Kgs.20.3!a -> 1Kgs.20.2!b`,
   `1Kgs.22.21!b -> 1Kgs.22.22!a`, `1Kgs.22.44 -> 1Kgs.22.43!b`,
   `Isa.63.19!b -> Isa.64.1`, `Ps.13.6!a -> Ps.13.5`, and
   `Ps.13.6!b -> Ps.13.6`. The `!b` cases are resolved by the inline KJV notes
   in the WLC XML; the pinned initial-chunk rule above uses `!a` mappings.
5. Merged Psalm superscriptions flow into KJV verse 1. For example, KJV
   `Psalms 3:1` has refs `["WLC Ps.3.1", "WLC Ps.3.2"]`, and KJV `Psalms 51:1`
   has refs `["WLC Ps.51.1", "WLC Ps.51.2", "WLC Ps.51.3"]`. Conversely,
   `Isa.63.19` splits into KJV `Isa.63.19` and `Isa.64.1`, and the KJV-note
   boundaries handle the `1Kgs` splits/joins.
6. The raw pinned WLC XML contains 23,213 `<verse>` elements; after
   VerseMap/KJV-note mapping, 23,144 KJV OT verses are populated. Every OT
   verse matches the expected KJV per-book count and contiguous chapter/verse
   numbering except KJV Nehemiah 7:68, which is supplied as described below.

### New Testament (RP `rp2018-2023` + 4 Scrivener supplement verses)

1. Read only the 27 canonical NT CSV files from
   `editions/rp2018-2023/csv/accented/no-variants/` in `/tmp`. Ignore
   `PA.csv` and `ACT24.csv`.
2. Strip RP paragraph markers (`¶`, a typographic markup symbol) and collapse
   whitespace; retain Greek letters, accents, breathing marks, and Greek
   punctuation (`;`, `·`, `.`, `,`, `’`, etc.). The resulting text is Unicode
   NFC-compatible Greek as supplied upstream.
3. Non-blank verses get `source_refs` of the form
   `RP rp2018-2023 <BYZ_CODE>.<chapter>.<verse>` (for example
   `RP rp2018-2023 MAT.1.1`), where `<BYZ_CODE>` is the upstream CSV filename
   code (e.g. `MAT`, `MAR`, `LUK`, `1CO`, `REV`).
4. The four blank rows in `LUK.csv` and `ACT.csv` are replaced by the
   Scrivener 1894 TR rendering and refs `Scrivener 1894 TR <Book>.<chapter>.<verse>`.

## Special alignments

All special alignments are duplicated in `source_text.json` under
`special_alignments` (each with `source_origin`, `source_refs`, upstream
repository/commit/file, and rationale), and summarized in
`source_summary.json`.

| Testament | KJV verse | Source refs | Source origin / rationale |
| --- | --- | --- | --- |
| OT | Nehemiah 7:68 | `["WLC Ezra.2.66 (supplied for KJV Neh.7.68)"]` | KJV Nehemiah 7 has 73 verses; WLC Nehemiah 7 has 72. `wlc/VerseMap.xml` (full) and the inline KJV note map WLC `Neh.7.68` to KJV `Neh.7.69`, so KJV `Neh.7.68` (horses and mules) has no separate WLC verse. The parallel public-domain WLC Hebrew text of `Ezra 2:66` is supplied, extracted identically from `wlc/Ezra.xml`. |
| NT | Luke 17:36 | `["Scrivener 1894 TR Luke.17.36"]` | Explicit blank row in RP `LUK.csv` (not in Byzantine tradition); supplied from Scrivener `textonly/LU.SCV`. |
| NT | Acts 8:37 | `["Scrivener 1894 TR Acts.8.37"]` | Explicit blank row in RP `ACT.csv`; supplied from Scrivener `textonly/AC.SCV`. |
| NT | Acts 15:34 | `["Scrivener 1894 TR Acts.15.34"]` | Explicit blank row in RP `ACT.csv`; supplied from Scrivener `textonly/AC.SCV`. |
| NT | Acts 24:7 | `["Scrivener 1894 TR Acts.24.7"]` | Explicit blank row in RP `ACT.csv`; supplied from Scrivener `textonly/AC.SCV`. |

## Verification

`scripts/fetch_sources.py` runs assertions before writing outputs. Independently
verifiable facts about `source_text.json`:

- Exactly 66 books with canonical order, ids, names, slugs, testaments, and
  languages. Old Testament: 39 books / 929 chapters / 23,145 verses. New
  Testament: 27 books / 260 chapters / 7,957 verses. Grand total: **1,189
  chapters / 31,102 verses**.
- Every chapter's verses are contiguous `1..N`; every book's chapter count and
  verse total match the KJV/Protestant expected counts (per-book counts are in
  `source_summary.json`).
- Every verse has non-empty `text` and non-empty, unique `source_refs`.
- Every OT verse contains Hebrew/Aramaic script (`U+0590..U+05FF`) and no Greek;
  every NT verse contains Greek script (`U+0370..U+03FF`, `U+1F00..U+1FFF`) and
  no Hebrew. (Daniel, Ezra, and Jeremiah are labeled `Hebrew/Aramaic`.)
- No forbidden markup appears in any verse text: no `{`, `}`, `<`, `>`, `/`,
  `¶`, `KJV:`, `lemma=`, `morph=`, `id="`, or `osisID`. OT text has no stray
  spaces around maqqef (`־`); no double spaces occur.
- The five special alignments above match the `source_refs` of their actual
  verses and are the only special alignments.

License/cleanliness audit (also recorded in `source_summary.json`
`license_audit`): public-domain text only; zero CC BY 4.0 annotations in
`source_text.json` or in the workspace; no raw upstream XML/CSV/SCV files in
`sources/`; upstream `/tmp` clones are not redistributed; no secrets or
credentials are created or stored.

## Reproducing and verifying checksums

From the repository root:

```sh
# Verify all derived-file checksums (source_text.json, summary, upstream
# checksums, this README, and the fetch script).
sha256sum -c sources/SHA256SUMS

# Rebuild outputs. Uses existing pinned clones in /tmp/t189_morphhb,
# /tmp/t189_byz, /tmp/t189_scriv when their HEAD equals the pinned commit;
# otherwise clones exact commits under /tmp/t189_fetch_cache/.
python3 scripts/fetch_sources.py
```

On regeneration, if `sources/upstream_checksums.json` exists, the script first
verifies every recorded upstream file SHA-256 and size against the `/tmp`
clones and fails on any mismatch before extraction. `source_text.json`,
`source_summary.json`, and `upstream_checksums.json` share the same
`generated_at` UTC timestamp; the script rewrites `SHA256SUMS` to match the new
files (including this README and `scripts/fetch_sources.py`). To reproduce a
fixed timestamp, set `SOURCE_GENERATED_AT` (ISO-8601 UTC) in the environment.
Because `generated_at` changes on each run, rerun the script after editing the
README or script so `sources/SHA256SUMS` stays current.

## Acknowledgments

- **Open Scriptures Hebrew Bible (OSHB)** / OpenScriptures —
  <https://github.com/openscriptures/morphhb>; attribution for the project:
  *"Original work of the Open Scriptures Hebrew Bible available at
  https://github.com/openscriptures/morphhb"*. Only public-domain WLC text was
  extracted; OSHB lemma/morphology annotations were not redistributed.
- **Westminster Leningrad Codex (WLC)** — public-domain Hebrew/Aramaic biblical
  text (J. Alan Groves Center for Advanced Biblical Research / Westminster
  Theological Seminary; originally edited by Christopher V. Kimball).
- **Robinson-Pierpont Byzantine Majority Text** (`rp2018-2023`), ByzTxt —
  <https://github.com/byztxt/byzantine-majority-text>; CC0 1.0 Universal /
  public domain, prepared by Dr. Maurice A. Robinson and maintained by ByzTxt.
- **Scrivener 1894 Textus Receptus** (`greektext-scrivener`), ByzTxt —
  <https://github.com/byztxt/greektext-scrivener>; "Public Domain. Copy
  freely.", edited by Dr. Maurice A. Robinson and maintained by Ulrik
  Sandborg-Petersen / Scripture Systems.
