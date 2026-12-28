#!/usr/bin/env python3
"""Fetch, verify, extract, and normalize public-domain Bible source texts.

Task: T-189 (SOURCES worker).

This script builds `sources/source_text.json` (66 books, 1,189 chapters,
31,102 verses in KJV/Protestant versification) from three pinned upstreams:

  1. OpenScriptures/morphhb (WLC Hebrew/Aramaic text ONLY; OSHB lemma/morph
     annotations are CC BY 4.0 and are stripped/never copied)
  2. byztxt/byzantine-majority-text, edition rp2018-2023, accented/no-variants
     CSVs (CC0 1.0 / public domain)
  3. byztxt/greektext-scrivener, textonly SCV files (public domain), used for
     exactly 4 KJV verses that are blank/absent in RP Byzantine.

Upstream files are read only from temporary clones under /tmp. No raw upstream
XML, CSV, SCV, or CC-BY-licensed content is copied into the repository.

Run from the repository root:

    python3 scripts/fetch_sources.py

If the pinned clones already exist under /tmp/t189_morphhb, /tmp/t189_byz,
and /tmp/t189_scriv (with the exact pinned HEAD commits), they are reused.
Otherwise the script clones the exact pinned commits under
/tmp/t189_fetch_cache/. If `sources/upstream_checksums.json` already exists,
its recorded SHA-256 hashes and sizes are verified before extraction.
"""

from __future__ import annotations

import csv
import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

# ---------------------------------------------------------------------------
# Pinned upstreams
# ---------------------------------------------------------------------------

MORPHHB_COMMIT = "db6c5c9b46b8f39346f10915ddb1a70dcd429901"
BYZ_COMMIT = "ec71074459e13b7ef9c3831fcc804d5e364f2dfc"
SCRIV_COMMIT = "6049a43b135ed870f843b83eb6a04764fc796678"

MORPHHB_URL = "https://github.com/OpenScriptures/morphhb"
BYZ_URL = "https://github.com/byztxt/byzantine-majority-text"
SCRIV_URL = "https://github.com/byztxt/greektext-scrivener"

MORPHHB_CLONE_URL = MORPHHB_URL + ".git"
BYZ_CLONE_URL = BYZ_URL + ".git"
SCRIV_CLONE_URL = SCRIV_URL + ".git"

BYZ_EDITION = "rp2018-2023"
BYZ_CSV_DIR = f"editions/{BYZ_EDITION}/csv/accented/no-variants"

REPO_ROOT = Path(__file__).resolve().parent.parent
SOURCES_DIR = REPO_ROOT / "sources"

# Existing analysis clones are reused if present; otherwise pinned clones are
# created here. Everything stays under /tmp.
CACHE_ROOT = Path("/tmp/t189_fetch_cache")

# ---------------------------------------------------------------------------
# Canonical Protestant/KJV canon
# ---------------------------------------------------------------------------

# Fields: order, id, name, slug, testament, language, chapters, verses, codes
# `wlc` is the morphhb OSIS book code; `byz` is the rp2018-2023 CSV code.
_BOOK_ROWS = [
    # --- Old Testament (39 books) ---
    (1, "genesis", "Genesis", "01-genesis", "OT", "Hebrew", 50, 1533, "Gen", None),
    (2, "exodus", "Exodus", "02-exodus", "OT", "Hebrew", 40, 1213, "Exod", None),
    (3, "leviticus", "Leviticus", "03-leviticus", "OT", "Hebrew", 27, 859, "Lev", None),
    (4, "numbers", "Numbers", "04-numbers", "OT", "Hebrew", 36, 1288, "Num", None),
    (5, "deuteronomy", "Deuteronomy", "05-deuteronomy", "OT", "Hebrew", 34, 959, "Deut", None),
    (6, "joshua", "Joshua", "06-joshua", "OT", "Hebrew", 24, 658, "Josh", None),
    (7, "judges", "Judges", "07-judges", "OT", "Hebrew", 21, 618, "Judg", None),
    (8, "ruth", "Ruth", "08-ruth", "OT", "Hebrew", 4, 85, "Ruth", None),
    (9, "1-samuel", "1 Samuel", "09-1-samuel", "OT", "Hebrew", 31, 810, "1Sam", None),
    (10, "2-samuel", "2 Samuel", "10-2-samuel", "OT", "Hebrew", 24, 695, "2Sam", None),
    (11, "1-kings", "1 Kings", "11-1-kings", "OT", "Hebrew", 22, 816, "1Kgs", None),
    (12, "2-kings", "2 Kings", "12-2-kings", "OT", "Hebrew", 25, 719, "2Kgs", None),
    (13, "1-chronicles", "1 Chronicles", "13-1-chronicles", "OT", "Hebrew", 29, 942, "1Chr", None),
    (14, "2-chronicles", "2 Chronicles", "14-2-chronicles", "OT", "Hebrew", 36, 822, "2Chr", None),
    (15, "ezra", "Ezra", "15-ezra", "OT", "Hebrew/Aramaic", 10, 280, "Ezra", None),
    (16, "nehemiah", "Nehemiah", "16-nehemiah", "OT", "Hebrew", 13, 406, "Neh", None),
    (17, "esther", "Esther", "17-esther", "OT", "Hebrew", 10, 167, "Esth", None),
    (18, "job", "Job", "18-job", "OT", "Hebrew", 42, 1070, "Job", None),
    (19, "psalms", "Psalms", "19-psalms", "OT", "Hebrew", 150, 2461, "Ps", None),
    (20, "proverbs", "Proverbs", "20-proverbs", "OT", "Hebrew", 31, 915, "Prov", None),
    (21, "ecclesiastes", "Ecclesiastes", "21-ecclesiastes", "OT", "Hebrew", 12, 222, "Eccl", None),
    (22, "song-of-solomon", "Song of Solomon", "22-song-of-solomon", "OT", "Hebrew", 8, 117, "Song", None),
    (23, "isaiah", "Isaiah", "23-isaiah", "OT", "Hebrew", 66, 1292, "Isa", None),
    (24, "jeremiah", "Jeremiah", "24-jeremiah", "OT", "Hebrew/Aramaic", 52, 1364, "Jer", None),
    (25, "lamentations", "Lamentations", "25-lamentations", "OT", "Hebrew", 5, 154, "Lam", None),
    (26, "ezekiel", "Ezekiel", "26-ezekiel", "OT", "Hebrew", 48, 1273, "Ezek", None),
    (27, "daniel", "Daniel", "27-daniel", "OT", "Hebrew/Aramaic", 12, 357, "Dan", None),
    (28, "hosea", "Hosea", "28-hosea", "OT", "Hebrew", 14, 197, "Hos", None),
    (29, "joel", "Joel", "29-joel", "OT", "Hebrew", 3, 73, "Joel", None),
    (30, "amos", "Amos", "30-amos", "OT", "Hebrew", 9, 146, "Amos", None),
    (31, "obadiah", "Obadiah", "31-obadiah", "OT", "Hebrew", 1, 21, "Obad", None),
    (32, "jonah", "Jonah", "32-jonah", "OT", "Hebrew", 4, 48, "Jonah", None),
    (33, "micah", "Micah", "33-micah", "OT", "Hebrew", 7, 105, "Mic", None),
    (34, "nahum", "Nahum", "34-nahum", "OT", "Hebrew", 3, 47, "Nah", None),
    (35, "habakkuk", "Habakkuk", "35-habakkuk", "OT", "Hebrew", 3, 56, "Hab", None),
    (36, "zephaniah", "Zephaniah", "36-zephaniah", "OT", "Hebrew", 3, 53, "Zeph", None),
    (37, "haggai", "Haggai", "37-haggai", "OT", "Hebrew", 2, 38, "Hag", None),
    (38, "zechariah", "Zechariah", "38-zechariah", "OT", "Hebrew", 14, 211, "Zech", None),
    (39, "malachi", "Malachi", "39-malachi", "OT", "Hebrew", 4, 55, "Mal", None),
    # --- New Testament (27 books) ---
    (40, "matthew", "Matthew", "40-matthew", "NT", "Koine Greek", 28, 1071, None, "MAT"),
    (41, "mark", "Mark", "41-mark", "NT", "Koine Greek", 16, 678, None, "MAR"),
    (42, "luke", "Luke", "42-luke", "NT", "Koine Greek", 24, 1151, None, "LUK"),
    (43, "john", "John", "43-john", "NT", "Koine Greek", 21, 879, None, "JOH"),
    (44, "acts", "Acts", "44-acts", "NT", "Koine Greek", 28, 1007, None, "ACT"),
    (45, "romans", "Romans", "45-romans", "NT", "Koine Greek", 16, 433, None, "ROM"),
    (46, "1-corinthians", "1 Corinthians", "46-1-corinthians", "NT", "Koine Greek", 16, 437, None, "1CO"),
    (47, "2-corinthians", "2 Corinthians", "47-2-corinthians", "NT", "Koine Greek", 13, 257, None, "2CO"),
    (48, "galatians", "Galatians", "48-galatians", "NT", "Koine Greek", 6, 149, None, "GAL"),
    (49, "ephesians", "Ephesians", "49-ephesians", "NT", "Koine Greek", 6, 155, None, "EPH"),
    (50, "philippians", "Philippians", "50-philippians", "NT", "Koine Greek", 4, 104, None, "PHP"),
    (51, "colossians", "Colossians", "51-colossians", "NT", "Koine Greek", 4, 95, None, "COL"),
    (52, "1-thessalonians", "1 Thessalonians", "52-1-thessalonians", "NT", "Koine Greek", 5, 89, None, "1TH"),
    (53, "2-thessalonians", "2 Thessalonians", "53-2-thessalonians", "NT", "Koine Greek", 3, 47, None, "2TH"),
    (54, "1-timothy", "1 Timothy", "54-1-timothy", "NT", "Koine Greek", 6, 113, None, "1TI"),
    (55, "2-timothy", "2 Timothy", "55-2-timothy", "NT", "Koine Greek", 4, 83, None, "2TI"),
    (56, "titus", "Titus", "56-titus", "NT", "Koine Greek", 3, 46, None, "TIT"),
    (57, "philemon", "Philemon", "57-philemon", "NT", "Koine Greek", 1, 25, None, "PHM"),
    (58, "hebrews", "Hebrews", "58-hebrews", "NT", "Koine Greek", 13, 303, None, "HEB"),
    (59, "james", "James", "59-james", "NT", "Koine Greek", 5, 108, None, "JAM"),
    (60, "1-peter", "1 Peter", "60-1-peter", "NT", "Koine Greek", 5, 105, None, "1PE"),
    (61, "2-peter", "2 Peter", "61-2-peter", "NT", "Koine Greek", 3, 61, None, "2PE"),
    (62, "1-john", "1 John", "62-1-john", "NT", "Koine Greek", 5, 105, None, "1JO"),
    (63, "2-john", "2 John", "63-2-john", "NT", "Koine Greek", 1, 13, None, "2JO"),
    (64, "3-john", "3 John", "64-3-john", "NT", "Koine Greek", 1, 14, None, "3JO"),
    (65, "jude", "Jude", "65-jude", "NT", "Koine Greek", 1, 25, None, "JUD"),
    (66, "revelation", "Revelation", "66-revelation", "NT", "Koine Greek", 22, 404, None, "REV"),
]

BOOKS = []
for _row in _BOOK_ROWS:
    (order, bid, name, slug, testament, language, chapters, verses, wlc, byz) = _row
    BOOKS.append(
        {
            "order": order,
            "id": bid,
            "name": name,
            "slug": slug,
            "testament": testament,
            "language": language,
            "chapters": chapters,
            "verses": verses,
            "wlc": wlc,
            "byz": byz,
        }
    )

OT_BOOKS = [b for b in BOOKS if b["testament"] == "OT"]
NT_BOOKS = [b for b in BOOKS if b["testament"] == "NT"]
BOOK_BY_ID = {b["id"]: b for b in BOOKS}

TOTAL_OT_CHAPTERS = sum(b["chapters"] for b in OT_BOOKS)
TOTAL_NT_CHAPTERS = sum(b["chapters"] for b in NT_BOOKS)
TOTAL_OT_VERSES = sum(b["verses"] for b in OT_BOOKS)
TOTAL_NT_VERSES = sum(b["verses"] for b in NT_BOOKS)

assert TOTAL_OT_CHAPTERS == 929
assert TOTAL_NT_CHAPTERS == 260
assert TOTAL_OT_VERSES == 23145
assert TOTAL_NT_VERSES == 7957

# ---------------------------------------------------------------------------
# Special alignments / supplemental verses
# ---------------------------------------------------------------------------

# Scrivener 1894 TR beta-code (textonly/*.SCV) is accentless and uses the
# Robinson convention q=psi, y=theta, v=final sigma.  The four verses below
# are decoded from the pinned SCV files; for output we use standard accented
# Unicode Greek, and `verify_greek_skeleton` asserts that the accented text
# has exactly the same letters as the decoded SCV source.
NT_SPECIALS = {
    ("luke", 17, 36): {
        "byz_code": "LUK",
        "scriv_file": "LU.SCV",
        "scriv_book_name": "Luke",
        "accented": "Δύο ἔσονται ἐν τῷ ἀγρῷ· ὁ εἷς παραληφθήσεται, καὶ ὁ ἕτερος ἀφεθήσεται.",
    },
    ("acts", 8, 37): {
        "byz_code": "ACT",
        "scriv_file": "AC.SCV",
        "scriv_book_name": "Acts",
        "accented": (
            "Εἶπεν δὲ ὁ Φίλιππος· Εἰ πιστεύεις ἐξ ὅλης τῆς καρδίας, ἔξεστιν. "
            "Ἀποκριθεὶς δὲ εἶπεν· Πιστεύω τὸν υἱὸν τοῦ θεοῦ εἶναι τὸν Ἰησοῦν Χριστόν."
        ),
    },
    ("acts", 15, 34): {
        "byz_code": "ACT",
        "scriv_file": "AC.SCV",
        "scriv_book_name": "Acts",
        "accented": "Ἔδοξεν δὲ τῷ Σίλᾳ ἐπιμεῖναι αὐτοῦ.",
    },
    ("acts", 24, 7): {
        "byz_code": "ACT",
        "scriv_file": "AC.SCV",
        "scriv_book_name": "Acts",
        "accented": (
            "Παρελθὼν δὲ Λυσίας ὁ χιλίαρχος μετὰ πολλῆς βίας "
            "ἐκ τῶν χειρῶν ἡμῶν ἀπήγαγεν."
        ),
    },
}

NEH_7_68_REF = "WLC Ezra.2.66 (supplied for KJV Neh.7.68)"

# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def now_utc() -> str:
    env = os.environ.get("SOURCE_GENERATED_AT")
    if env:
        return env
    return (
        _dt.datetime.now(_dt.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def run_git(args: list[str], cwd: Path | None = None) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd) if cwd else None,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    return proc.stdout.strip()


def repo_head(path: Path) -> str | None:
    if not (path / ".git").exists():
        return None
    try:
        return run_git(["rev-parse", "HEAD"], cwd=path)
    except subprocess.CalledProcessError:
        return None


def ensure_repo(
    label: str,
    url: str,
    commit: str,
    existing_candidates: list[Path],
    cache_dest: Path,
) -> Path:
    """Return a /tmp clone whose HEAD is exactly `commit`."""
    for cand in existing_candidates:
        if repo_head(cand) == commit:
            print(f"[cache] {label}: reusing {cand} @ {commit[:12]}")
            return cand
        if cand.exists():
            print(
                f"[cache] {label}: ignoring {cand} "
                f"(HEAD={repo_head(cand)})"
            )

    if repo_head(cache_dest) != commit:
        if cache_dest.exists():
            shutil.rmtree(cache_dest)
        cache_dest.parent.mkdir(parents=True, exist_ok=True)
        print(f"[fetch] {label}: cloning pinned {commit} from {url} -> {cache_dest}")
        cache_dest.mkdir(parents=True)
        run_git(["init", "-q"], cwd=cache_dest)
        run_git(["remote", "add", "origin", url], cwd=cache_dest)
        try:
            run_git(["fetch", "--depth", "1", "origin", commit], cwd=cache_dest)
            run_git(["checkout", "-q", "--detach", "FETCH_HEAD"], cwd=cache_dest)
        except subprocess.CalledProcessError:
            # Fallback for servers that do not allow fetching a bare SHA.
            shutil.rmtree(cache_dest)
            run_git(["clone", "-q", url, str(cache_dest)])
            run_git(["checkout", "-q", "--detach", commit], cwd=cache_dest)
    head = repo_head(cache_dest)
    if head != commit:
        raise RuntimeError(
            f"{label}: expected commit {commit}, got {head} at {cache_dest}"
        )
    print(f"[fetch] {label}: ready {cache_dest} @ {commit[:12]}")
    return cache_dest


def local_name(tag: str) -> str:
    return tag.split("}", 1)[-1]


def strip_subref(ref: str) -> str:
    """Strip OSIS sub-reference suffixes such as `!a` / `!b`."""
    return ref.split("!", 1)[0]


def normalize_nt_text(raw: str) -> str:
    """Remove RP paragraph markers and collapse whitespace."""
    text = raw.replace("¶", "")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def greek_skeleton(text: str) -> str:
    """Letter-only comparison key for Unicode Greek."""
    text = unicodedata.normalize("NFD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower().replace("ς", "σ")
    letters = []
    for ch in text:
        if "\u0370" <= ch <= "\u03ff" or "\u1f00" <= ch <= "\u1fff":
            letters.append(ch)
    return "".join(letters).replace("ς", "σ")


# ---------------------------------------------------------------------------
# 1. OpenScriptures/morphhb WLC extraction (public-domain text only)
# ---------------------------------------------------------------------------


def load_versemap(path: Path) -> tuple[dict[str, str], dict[str, str]]:
    root = ET.parse(path).getroot()
    full: dict[str, str] = {}
    partial: dict[str, str] = {}
    for book_el in root:
        for v in book_el:
            wlc = v.get("wlc")
            kjv = v.get("kjv")
            typ = v.get("type")
            if not wlc or not kjv:
                continue
            if typ == "full":
                full[wlc] = kjv
            elif typ == "partial":
                partial[wlc] = kjv
            else:
                raise RuntimeError(f"Unknown VerseMap type {typ!r}: {v.attrib}")
    if len(full) != 1971 or len(partial) != 7:
        raise RuntimeError(
            f"Unexpected VerseMap counts: full={len(full)}, partial={len(partial)}"
        )
    return full, partial


def wlc_initial_target(
    vosid: str, full: dict[str, str], partial: dict[str, str]
) -> str:
    # Explicit pinned rule from analysis:
    #   partial mapping `oid!a` if present, else full mapping, else own oid.
    partial_a = partial.get(vosid + "!a")
    if partial_a is not None:
        return strip_subref(partial_a)
    full_map = full.get(vosid)
    if full_map is not None:
        return strip_subref(full_map)
    return vosid


def extract_wlc_verse_chunks(
    verse_el: ET.Element,
    initial_target: str,
    book_oid: str,
) -> list[tuple[str, str, str]]:
    """Return [(target_ch, target_v, text)] chunks for one WLC <verse>.

    Only `<w>` textual content (with `/` morpheme dividers removed) and the
    meaningful punctuation `<seg>` types (maqqef, sof pasuq, paseq) are kept.
    All attributes on `<w>` (lemma, morph, id, n, type) are ignored; all
    non-KJV `<note>` elements (editorial, variant/qere, etc.) are omitted.
    KJV notes are used only as versification boundary markers.
    """
    target = initial_target
    chunks: list[tuple[str, str, str]] = []
    buf = ""
    join_next = False

    def flush() -> None:
        nonlocal buf, join_next
        if buf:
            parts = target.split(".")
            if len(parts) != 3 or parts[0] != book_oid:
                raise RuntimeError(
                    f"Bad target {target!r} while extracting {book_oid}"
                )
            chunks.append((parts[1], parts[2], buf))
            buf = ""
        join_next = False

    def add_word(word: str) -> None:
        nonlocal buf, join_next
        if not word:
            return
        if not buf:
            buf = word
        elif join_next:
            buf += word
        else:
            buf += " " + word
        join_next = False

    for child in verse_el:
        tag = local_name(child.tag)
        if tag == "w":
            # itertext() also captures letters inside nested <seg> elements
            # (x-large, x-small, x-suspended) inside a word.
            word = "".join(child.itertext()).replace("/", "").strip()
            add_word(word)
        elif tag == "seg":
            seg_type = child.get("type")
            if seg_type == "x-maqqef":
                if buf:
                    buf += "־"
                    join_next = True
                else:
                    add_word("־")
            elif seg_type == "x-sof-pasuq":
                if buf:
                    buf += "׃"
                else:
                    add_word("׃")
            elif seg_type == "x-paseq":
                if buf:
                    buf += " ׀"
                else:
                    buf = "׀"
                join_next = False
            # x-samekh, x-pe, x-reversednun, and all other markup are omitted.
        elif tag == "note":
            note_text = "".join(child.itertext()).strip()
            if note_text.startswith("KJV:"):
                flush()
                ref = note_text[4:].strip()
                target = strip_subref(ref)
            # Every other note is editorial/apparatus content and is omitted.
        # No other direct child element types occur in the pinned WLC files.

    flush()
    return chunks


def extract_wlc_books(morphhb_dir: Path) -> dict[str, dict[tuple[int, int], list[tuple[str, str]]]]:
    wlc_dir = morphhb_dir / "wlc"
    full, partial = load_versemap(wlc_dir / "VerseMap.xml")
    results: dict[str, dict[tuple[int, int], list[tuple[str, str]]]] = {}

    for book in OT_BOOKS:
        oid = book["wlc"]
        path = wlc_dir / f"{oid}.xml"
        if not path.is_file():
            raise FileNotFoundError(path)
        root = ET.parse(path).getroot()
        out: dict[tuple[int, int], list[tuple[str, str]]] = defaultdict(list)
        wlc_verse_count = 0
        for verse in root.iter():
            if local_name(verse.tag) != "verse":
                continue
            wlc_verse_count += 1
            vosid = verse.get("osisID")
            if not vosid:
                raise RuntimeError(f"verse without osisID in {path}")
            initial = wlc_initial_target(vosid, full, partial)
            for ch_s, v_s, text in extract_wlc_verse_chunks(verse, initial, oid):
                out[(int(ch_s), int(v_s))].append((vosid, text))
        results[oid] = dict(out)
    return results


# ---------------------------------------------------------------------------
# 2. byztxt/byzantine-majority-text (RP rp2018-2023) NT extraction
# ---------------------------------------------------------------------------


def extract_byz_nt(
    byz_dir: Path,
) -> dict[str, dict[tuple[int, int], tuple[str, list[str]]]]:
    csv_dir = byz_dir / BYZ_CSV_DIR
    if not csv_dir.is_dir():
        raise FileNotFoundError(csv_dir)
    results: dict[str, dict[tuple[int, int], tuple[str, list[str]]]] = {}

    canonical_codes = {b["byz"] for b in NT_BOOKS}
    actual_codes = {p.stem for p in csv_dir.glob("*.csv")}
    # Only the 27 canonical books are read; auxiliary PA.csv and ACT24.csv
    # are deliberately ignored.
    if not canonical_codes.issubset(actual_codes):
        raise RuntimeError(
            f"Missing NT CSV files: {sorted(canonical_codes - actual_codes)}"
        )

    special_index = {
        (book_id, ch, v): spec for (book_id, ch, v), spec in NT_SPECIALS.items()
    }

    for book in NT_BOOKS:
        code = book["byz"]
        path = csv_dir / f"{code}.csv"
        with path.open(newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            if reader.fieldnames != ["chapter", "verse", "text"]:
                raise RuntimeError(f"Unexpected CSV header in {path}: {reader.fieldnames}")
            rows = list(reader)

        data: dict[tuple[int, int], tuple[str, list[str]]] = {}
        for row in rows:
            ch = int(row["chapter"])
            v = int(row["verse"])
            key = (book["id"], ch, v)
            text = normalize_nt_text(row["text"])
            if not text:
                spec = special_index.get(key)
                if spec is None:
                    raise RuntimeError(
                        f"Unexpected blank RP verse {code} {ch}:{v} in {path}"
                    )
                if spec["byz_code"] != code:
                    raise RuntimeError(f"Special verse code mismatch for {key}")
                text = spec["accented"]
                ref = f"Scrivener 1894 TR {spec['scriv_book_name']}.{ch}.{v}"
                refs = [ref]
            else:
                refs = [f"RP {BYZ_EDITION} {code}.{ch}.{v}"]
            if (ch, v) in data:
                raise RuntimeError(f"Duplicate RP verse {code} {ch}:{v}")
            data[(ch, v)] = (text, refs)
        results[code] = data
    return results


# ---------------------------------------------------------------------------
# 3. byztxt/greektext-scrivener supplemental SCV decoding
# ---------------------------------------------------------------------------

# Robinson SCV letter convention observed in the pinned LU.SCV / AC.SCV files:
# q=psi, y=theta, v=final sigma (distinct from some other Beta Code tables).
SCRIV_BETA_MAP = {
    "a": "α", "b": "β", "g": "γ", "d": "δ", "e": "ε", "z": "ζ", "h": "η",
    "q": "ψ", "i": "ι", "k": "κ", "l": "λ", "m": "μ", "n": "ν", "x": "ξ",
    "o": "ο", "p": "π", "r": "ρ", "s": "σ", "t": "τ", "u": "υ", "f": "φ",
    "c": "χ", "y": "θ", "w": "ω",
    "A": "Α", "B": "Β", "G": "Γ", "D": "Δ", "E": "Ε", "Z": "Ζ", "H": "Η",
    "Q": "Ψ", "I": "Ι", "K": "Κ", "L": "Λ", "M": "Μ", "N": "Ν", "X": "Ξ",
    "O": "Ο", "P": "Π", "R": "Ρ", "S": "Σ", "T": "Τ", "U": "Υ", "F": "Φ",
    "C": "Χ", "Y": "Θ", "W": "Ω",
    "v": "ς",
    "V": "Σ",
}


def decode_scriv_beta(beta: str) -> str:
    out_words = []
    for word in beta.split():
        letters = []
        for ch in word:
            if ch not in SCRIV_BETA_MAP:
                raise RuntimeError(f"Unexpected Beta Code character {ch!r} in {beta!r}")
            letters.append(SCRIV_BETA_MAP[ch])
        out_words.append("".join(letters))
    return " ".join(out_words)


def parse_scv_verses(path: Path) -> dict[tuple[int, int], str]:
    """Parse a Scrivener textonly SCV file into {(chapter, verse): beta text}."""
    verse_re = re.compile(r"^\s*(\d+):(\d+)\s+(.*)$")
    verses: dict[tuple[int, int], str] = {}
    current: tuple[int, int] | None = None
    with path.open("r", encoding="latin-1") as fh:
        for raw_line in fh:
            line = raw_line.rstrip("\r\n")
            if not line.strip():
                continue
            m = verse_re.match(line)
            if m:
                current = (int(m.group(1)), int(m.group(2)))
                verses[current] = m.group(3).strip()
            elif current is not None and line[:1].isspace():
                verses[current] = (verses[current] + " " + line.strip()).strip()
            else:
                # Book headings such as "[EUAGGELION TO KATA LOUKAN]".
                current = None
    return verses


def verify_scriv_specials(scriv_dir: Path) -> dict[tuple[str, int, int], str]:
    """Verify the four SCV verses and return their accented Unicode text."""
    parsed_cache: dict[str, dict[tuple[int, int], str]] = {}
    decoded_beta: dict[tuple[str, int, int], str] = {}

    for (book_id, ch, v), spec in NT_SPECIALS.items():
        fname = spec["scriv_file"]
        if fname not in parsed_cache:
            parsed_cache[fname] = parse_scv_verses(scriv_dir / "textonly" / fname)
        raw_beta = parsed_cache[fname].get((ch, v))
        if not raw_beta:
            raise RuntimeError(f"Missing {fname} {ch}:{v} in Scrivener SCV")
        decoded = decode_scriv_beta(raw_beta)
        accented = spec["accented"]
        if greek_skeleton(decoded) != greek_skeleton(accented):
            raise RuntimeError(
                "Accented Greek rendering does not match decoded SCV letters:\n"
                f"  {fname} {ch}:{v}\n"
                f"  decoded:  {decoded}\n"
                f"  accented: {accented}\n"
                f"  skeleton: {greek_skeleton(decoded)} vs {greek_skeleton(accented)}"
            )
        decoded_beta[(book_id, ch, v)] = raw_beta
    return decoded_beta


# ---------------------------------------------------------------------------
# Upstream file inventory + hash verification
# ---------------------------------------------------------------------------

MORPHHB_LICENSE_FILE = "LICENSE.md"
MORPHHB_README_FILE = "README.md"
BYZ_LICENSE_FILE = "LICENSE"
BYZ_README_FILE = "README.md"
BYZ_EDITION_README = f"editions/{BYZ_EDITION}/README.md"
BYZ_MANIFEST = f"editions/{BYZ_EDITION}/manifest.json"
SCRIV_README_FILE = "README.md"


def build_upstream_inventory(
    morphhb_dir: Path, byz_dir: Path, scriv_dir: Path
) -> dict:
    def raw_url(repo_url: str, commit: str, rel_path: str) -> str:
        owner_repo = repo_url.split("github.com/", 1)[1]
        return f"https://raw.githubusercontent.com/{owner_repo}/{commit}/{rel_path}"

    def file_entry(
        repo_key: str,
        repo_url: str,
        commit: str,
        repo_dir: Path,
        rel_path: str,
        role: str,
        license_label: str,
    ) -> dict:
        p = repo_dir / rel_path
        if not p.is_file():
            raise FileNotFoundError(p)
        return {
            "path": rel_path,
            "url": raw_url(repo_url, commit, rel_path),
            "sha256": sha256_file(p),
            "size": p.stat().st_size,
            "role": role,
            "license": license_label,
        }

    morphhb_files = []
    wlc_license = (
        "Public Domain (WLC text only; OSHB lemma/morphology CC BY 4.0 "
        "annotations stripped and not redistributed)"
    )
    for b in OT_BOOKS:
        rel = f"wlc/{b['wlc']}.xml"
        morphhb_files.append(
            file_entry("morphhb", MORPHHB_URL, MORPHHB_COMMIT, morphhb_dir, rel, "text", wlc_license)
        )
    morphhb_files.append(
        file_entry("morphhb", MORPHHB_URL, MORPHHB_COMMIT, morphhb_dir, "wlc/VerseMap.xml", "mapping", wlc_license)
    )
    morphhb_files.append(
        file_entry(
            "morphhb", MORPHHB_URL, MORPHHB_COMMIT, morphhb_dir, MORPHHB_LICENSE_FILE,
            "license_evidence",
            "License evidence only (project CC BY 4.0; WLC text public domain); not redistributed",
        )
    )
    morphhb_files.append(
        file_entry(
            "morphhb", MORPHHB_URL, MORPHHB_COMMIT, morphhb_dir, MORPHHB_README_FILE,
            "license_evidence",
            "License evidence only (project CC BY 4.0; WLC text public domain); not redistributed",
        )
    )

    byz_files = []
    byz_license = "CC0 1.0 Universal / Public Domain"
    for b in NT_BOOKS:
        rel = f"{BYZ_CSV_DIR}/{b['byz']}.csv"
        byz_files.append(
            file_entry("byz", BYZ_URL, BYZ_COMMIT, byz_dir, rel, "text", byz_license)
        )
    for rel, role, label in [
        (BYZ_LICENSE_FILE, "license_evidence", "License evidence (CC0 1.0 Universal / Public Domain); not redistributed"),
        (BYZ_README_FILE, "license_evidence", "License/provenance evidence; not redistributed"),
        (BYZ_EDITION_README, "provenance_metadata", "Edition metadata (documents four blank NT verses); not redistributed"),
        (BYZ_MANIFEST, "provenance_metadata", "Edition provenance metadata; not redistributed"),
    ]:
        byz_files.append(
            file_entry("byz", BYZ_URL, BYZ_COMMIT, byz_dir, rel, role, label)
        )

    scriv_files = []
    scriv_license = "Public Domain (upstream README: 'Public Domain. Copy freely.')"
    for rel, role in [
        ("textonly/LU.SCV", "text_supplement"),
        ("textonly/AC.SCV", "text_supplement"),
    ]:
        scriv_files.append(
            file_entry("scriv", SCRIV_URL, SCRIV_COMMIT, scriv_dir, rel, role, scriv_license)
        )
    scriv_files.append(
        file_entry(
            "scriv", SCRIV_URL, SCRIV_COMMIT, scriv_dir, SCRIV_README_FILE,
            "license_evidence",
            "License evidence (Public Domain. Copy freely.); not redistributed",
        )
    )

    return {
        "schema_version": 1,
        "upstreams": [
            {
                "key": "morphhb",
                "name": "Open Scriptures Hebrew Bible (morphhb) — WLC text extraction only",
                "url": MORPHHB_URL,
                "commit": MORPHHB_COMMIT,
                "license": (
                    "WLC Hebrew/Aramaic text: Public Domain. OSHB lemma/morphology "
                    "annotations: CC BY 4.0 (NOT redistributed; stripped)."
                ),
                "redistributed_in_workspace": "stripped WLC text only (derived JSON)",
                "files": morphhb_files,
            },
            {
                "key": "byz",
                "name": "Byzantine Majority Text (Robinson-Pierpont rp2018-2023)",
                "url": BYZ_URL,
                "commit": BYZ_COMMIT,
                "license": "CC0 1.0 Universal / Public Domain (upstream LICENSE and README)",
                "redistributed_in_workspace": "normalized Unicode Greek text only (derived JSON)",
                "files": byz_files,
            },
            {
                "key": "scriv",
                "name": "Scrivener 1894 Textus Receptus (greektext-scrivener)",
                "url": SCRIV_URL,
                "commit": SCRIV_COMMIT,
                "license": "Public Domain (upstream README: 'Public Domain. Copy freely.')",
                "redistributed_in_workspace": "4 supplemental verses (derived JSON only)",
                "files": scriv_files,
            },
        ],
    }


def verify_recorded_upstream_hashes(
    existing: dict, repo_dirs: dict[str, Path]
) -> int:
    checked = 0
    for upstream in existing.get("upstreams", []):
        key = upstream.get("key")
        if key not in repo_dirs:
            raise RuntimeError(f"Unknown upstream key in recorded checksums: {key}")
        repo_dir = repo_dirs[key]
        expected_commit = {
            "morphhb": MORPHHB_COMMIT,
            "byz": BYZ_COMMIT,
            "scriv": SCRIV_COMMIT,
        }[key]
        if upstream.get("commit") != expected_commit:
            raise RuntimeError(
                f"Recorded commit for {key} ({upstream.get('commit')}) != pinned {expected_commit}"
            )
        for f in upstream.get("files", []):
            p = repo_dir / f["path"]
            if not p.is_file():
                raise RuntimeError(f"Recorded upstream file missing: {p}")
            actual_sha = sha256_file(p)
            actual_size = p.stat().st_size
            if actual_sha != f.get("sha256") or actual_size != f.get("size"):
                raise RuntimeError(
                    f"Upstream hash/size mismatch for {key}:{f['path']}: "
                    f"recorded {f.get('sha256')}/{f.get('size')}, "
                    f"actual {actual_sha}/{actual_size}"
                )
            checked += 1
    return checked


# ---------------------------------------------------------------------------
# Build canonical source_text.json
# ---------------------------------------------------------------------------


def build_source_text(
    wlc_data: dict[str, dict[tuple[int, int], list[tuple[str, str]]]],
    byz_data: dict[str, dict[tuple[int, int], tuple[str, list[str]]]],
    scriv_beta: dict[tuple[str, int, int], str],
) -> tuple[list[dict], list[dict]]:
    """Return (books, special_alignments)."""
    books_out: list[dict] = []
    special_alignments: list[dict] = []

    # Map each canonical book's verse count per chapter by splitting the
    # contiguous KJV verse range using the actual extracted verse keys.
    for book in BOOKS:
        testament = book["testament"]
        chapters_out: list[dict] = []

        if testament == "OT":
            oid = book["wlc"]
            data = wlc_data[oid]
            # Determine verse counts per chapter from available mapped keys.
            chapter_max: dict[int, int] = {}
            for (ch, v) in data:
                chapter_max[ch] = max(chapter_max.get(ch, 0), v)
            if sorted(chapter_max) != list(range(1, book["chapters"] + 1)):
                raise RuntimeError(
                    f"{book['id']}: chapter keys {sorted(chapter_max)} != 1..{book['chapters']}"
                )
            for ch in range(1, book["chapters"] + 1):
                verses_out = []
                for v in range(1, chapter_max[ch] + 1):
                    chunks = data.get((ch, v))
                    if not chunks:
                        # The single missing OT verse is KJV Neh.7.68; supply
                        # public-domain WLC Ezra 2:66 (parallel verse).
                        if (book["id"], ch, v) == ("nehemiah", 7, 68):
                            ezra = wlc_data["Ezra"].get((2, 66))
                            if not ezra:
                                raise RuntimeError("WLC Ezra 2:66 missing for Neh 7:68 supply")
                            text = " ".join(t for _ref, t in ezra).strip()
                            refs = [NEH_7_68_REF]
                        else:
                            raise RuntimeError(
                                f"Missing composed OT verse {book['id']} {ch}:{v}"
                            )
                    else:
                        text = " ".join(t for _src, t in chunks).strip()
                        seen = []
                        for src_oid, _t in chunks:
                            if src_oid not in seen:
                                seen.append(src_oid)
                        refs = [f"WLC {src}" for src in seen]
                    verses_out.append(
                        {"verse": v, "text": text, "source_refs": refs}
                    )
                chapters_out.append({"chapter": ch, "verses": verses_out})
        else:
            code = book["byz"]
            data = byz_data[code]
            chapter_max = {}
            for (ch, v) in data:
                chapter_max[ch] = max(chapter_max.get(ch, 0), v)
            if sorted(chapter_max) != list(range(1, book["chapters"] + 1)):
                raise RuntimeError(
                    f"{book['id']}: chapter keys {sorted(chapter_max)} != 1..{book['chapters']}"
                )
            for ch in range(1, book["chapters"] + 1):
                verses_out = []
                for v in range(1, chapter_max[ch] + 1):
                    item = data.get((ch, v))
                    if item is None:
                        raise RuntimeError(f"Missing NT verse {book['id']} {ch}:{v}")
                    text, refs = item
                    verses_out.append(
                        {"verse": v, "text": text, "source_refs": list(refs)}
                    )
                chapters_out.append({"chapter": ch, "verses": verses_out})

        books_out.append(
            {
                "order": book["order"],
                "id": book["id"],
                "name": book["name"],
                "slug": book["slug"],
                "testament": testament,
                "language": book["language"],
                "chapters": chapters_out,
            }
        )

    # Special alignment metadata (OT Neh 7:68; 4 NT verses).
    special_alignments.append(
        {
            "testament": "OT",
            "book_id": "nehemiah",
            "book_slug": "16-nehemiah",
            "book_name": "Nehemiah",
            "chapter": 7,
            "verse": 68,
            "source_origin": (
                "WLC Hebrew text of Ezra 2:66, extracted identically from "
                "OpenScriptures/morphhb commit "
                f"{MORPHHB_COMMIT} (wlc/Ezra.xml; public-domain WLC text), "
                "supplied for KJV Nehemiah 7:68"
            ),
            "source_refs": [NEH_7_68_REF],
            "upstream_repository": MORPHHB_URL,
            "upstream_commit": MORPHHB_COMMIT,
            "upstream_file": "wlc/Ezra.xml",
            "rationale": (
                "KJV Nehemiah 7 has 73 verses but WLC Nehemiah 7 has 72. "
                "wlc/VerseMap.xml maps WLC Neh.7.68 -> KJV Neh.7.69 (full), and "
                "the inline KJV note in wlc/Neh.xml confirms that WLC Neh.7.68 "
                "begins KJV Neh.7.69. KJV Neh.7.68 (horses and mules) is absent "
                "as a separate WLC verse, so the parallel public-domain WLC "
                "Hebrew text of Ezra 2:66 is supplied for exactly this verse."
            ),
        }
    )

    for (book_id, ch, v), spec in NT_SPECIALS.items():
        book = BOOK_BY_ID[book_id]
        ref = f"Scrivener 1894 TR {spec['scriv_book_name']}.{ch}.{v}"
        special_alignments.append(
            {
                "testament": "NT",
                "book_id": book_id,
                "book_slug": book["slug"],
                "book_name": book["name"],
                "chapter": ch,
                "verse": v,
                "source_origin": (
                    f"Scrivener 1894 Textus Receptus, textonly/{spec['scriv_file']} "
                    f"from byztxt/greektext-scrivener commit {SCRIV_COMMIT} "
                    "(public domain), converted from Beta Code to Unicode Greek; "
                    f"supplied for KJV {spec['scriv_book_name']} {ch}:{v}"
                ),
                "source_refs": [ref],
                "upstream_repository": SCRIV_URL,
                "upstream_commit": SCRIV_COMMIT,
                "upstream_file": f"textonly/{spec['scriv_file']}",
                "upstream_beta_code": scriv_beta[(book_id, ch, v)],
                "rationale": (
                    "This verse is not part of the Byzantine/RP tradition and "
                    f"appears as an explicit blank row in {BYZ_CSV_DIR}/"
                    f"{spec['byz_code']}.csv (RP rp2018-2023). It is supplied "
                    "from the public-domain Scrivener 1894 Textus Receptus SCV "
                    "text for exactly this KJV verse; the script asserts the "
                    "accented Unicode Greek has the same Greek letter skeleton "
                    "as the decoded SCV Beta Code."
                ),
            }
        )

    return books_out, special_alignments


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------

_HEBREW_RE = re.compile(r"[\u0590-\u05ff]")
_GREEK_RE = re.compile(r"[\u0370-\u03ff\u1f00-\u1fff]")
_FORBIDDEN_SUBSTRINGS = ["{", "}", "<", ">", "/", "KJV:", "¶"]
_FORBIDDEN_ATTR_MARKERS = ["lemma=", "morph=", 'id="', "osisID"]


def verify_source_text(doc: dict) -> None:
    assert doc["schema_version"] == 1
    books = doc["books"]
    assert len(books) == 66, len(books)
    assert [b["slug"] for b in books] == [b["slug"] for b in BOOKS]
    assert [b["order"] for b in books] == list(range(1, 67))
    assert [b["id"] for b in books] == [b["id"] for b in BOOKS]
    assert all(b["slug"] == f"{b['order']:02d}-{b['id']}" for b in books)

    chapter_total = 0
    verse_total = 0
    ot_verse_total = 0
    nt_verse_total = 0
    ot_chapter_total = 0
    nt_chapter_total = 0

    for book, expected in zip(books, BOOKS):
        assert book["id"] == expected["id"]
        assert book["name"] == expected["name"]
        assert book["testament"] == expected["testament"]
        assert book["language"] == expected["language"]
        chapters = book["chapters"]
        assert len(chapters) == expected["chapters"], (
            book["id"],
            len(chapters),
            expected["chapters"],
        )
        book_verses = 0
        for ci, ch_obj in enumerate(chapters, start=1):
            assert ch_obj["chapter"] == ci
            verses = ch_obj["verses"]
            assert len(verses) > 0
            for vi, v_obj in enumerate(verses, start=1):
                assert v_obj["verse"] == vi
                text = v_obj["text"]
                refs = v_obj["source_refs"]
                assert isinstance(text, str) and text.strip()
                assert isinstance(refs, list) and refs
                assert all(isinstance(r, str) and r.strip() for r in refs)
                assert len(refs) == len(set(refs)), (book["id"], ci, vi, refs)
                # No markup, XML/HTML, OSIS attributes, morpheme separators,
                # KJV boundary notes, or RP pilcrow markers.
                for bad in _FORBIDDEN_SUBSTRINGS + _FORBIDDEN_ATTR_MARKERS:
                    assert bad not in text, (book["id"], ci, vi, bad, text[:80])
                assert "  " not in text, (book["id"], ci, vi, "double space")
                if book["testament"] == "OT":
                    assert _HEBREW_RE.search(text), (book["id"], ci, vi)
                    assert "־ " not in text and " ־" not in text, (
                        book["id"], ci, vi, "stray maqqef space"
                    )
                    assert not _GREEK_RE.search(text), (book["id"], ci, vi)
                else:
                    assert _GREEK_RE.search(text), (book["id"], ci, vi)
                    assert not _HEBREW_RE.search(text), (book["id"], ci, vi)
                book_verses += 1
        assert book_verses == expected["verses"], (
            book["id"],
            book_verses,
            expected["verses"],
        )
        chapter_total += len(chapters)
        verse_total += book_verses
        if book["testament"] == "OT":
            ot_verse_total += book_verses
            ot_chapter_total += len(chapters)
        else:
            nt_verse_total += book_verses
            nt_chapter_total += len(chapters)

    assert ot_chapter_total == 929
    assert nt_chapter_total == 260
    assert chapter_total == 1189
    assert ot_verse_total == 23145
    assert nt_verse_total == 7957
    assert verse_total == 31102

    # Special alignments must match actual verse refs.
    lookup = {}
    for b in books:
        for ch_obj in b["chapters"]:
            for v_obj in ch_obj["verses"]:
                lookup[(b["id"], ch_obj["chapter"], v_obj["verse"])] = v_obj
    for sa in doc["special_alignments"]:
        key = (sa["book_id"], sa["chapter"], sa["verse"])
        assert key in lookup, key
        assert lookup[key]["source_refs"] == sa["source_refs"], key
    special_keys = {(s["book_id"], s["chapter"], s["verse"]) for s in doc["special_alignments"]}
    expected_special_keys = {("nehemiah", 7, 68)} | set(NT_SPECIALS)
    assert special_keys == expected_special_keys, special_keys


# ---------------------------------------------------------------------------
# Summary + output
# ---------------------------------------------------------------------------


def build_summary(doc: dict, upstream_inventory: dict) -> dict:
    per_book = []
    for b in doc["books"]:
        counts = [len(ch["verses"]) for ch in b["chapters"]]
        per_book.append(
            {
                "order": b["order"],
                "id": b["id"],
                "slug": b["slug"],
                "name": b["name"],
                "testament": b["testament"],
                "language": b["language"],
                "chapters": len(b["chapters"]),
                "verses": sum(counts),
                "verses_per_chapter": counts,
            }
        )

    ot_books = [p for p in per_book if p["testament"] == "OT"]
    nt_books = [p for p in per_book if p["testament"] == "NT"]

    return {
        "schema_version": 1,
        "generated_at": doc["generated_at"],
        "totals": {
            "books": len(per_book),
            "chapters": sum(p["chapters"] for p in per_book),
            "verses": sum(p["verses"] for p in per_book),
            "ot": {
                "books": len(ot_books),
                "chapters": sum(p["chapters"] for p in ot_books),
                "verses": sum(p["verses"] for p in ot_books),
            },
            "nt": {
                "books": len(nt_books),
                "chapters": sum(p["chapters"] for p in nt_books),
                "verses": sum(p["verses"] for p in nt_books),
            },
        },
        "canonical_slugs": [p["slug"] for p in per_book],
        "per_book": per_book,
        "special_alignments": [
            {
                "testament": s["testament"],
                "book_id": s["book_id"],
                "chapter": s["chapter"],
                "verse": s["verse"],
                "source_origin": s["source_origin"],
                "source_refs": s["source_refs"],
            }
            for s in doc["special_alignments"]
        ],
        "license_audit": {
            "result": "pass",
            "policy": (
                "Only public-domain original-language biblical text is stored "
                "in sources/source_text.json. OSHB CC BY 4.0 lemma/morphology "
                "annotations were stripped during extraction and are not "
                "redistributed in this workspace."
            ),
            "source_text_contains_only_public_domain_text": True,
            "cc_by_material_in_source_text": False,
            "cc_by_material_redistributed_in_workspace": False,
            "raw_upstream_files_in_sources_dir": False,
            "non_public_domain_contamination_findings": [],
            "upstreams": [
                {
                    "key": u["key"],
                    "name": u["name"],
                    "url": u["url"],
                    "commit": u["commit"],
                    "license": u["license"],
                    "file_count": len(u["files"]),
                    "redistributed_in_workspace": u["redistributed_in_workspace"],
                }
                for u in upstream_inventory["upstreams"]
            ],
            "workspace_storage_note": (
                "Upstream XML/CSV/SCV files are read only from /tmp clones "
                "and are never copied into the repository. sources/ contains "
                "only derived JSON, checksums, and documentation."
            ),
            "notes": [
                "OpenScriptures/morphhb: only <w> textual content from wlc/*.xml is extracted; / morpheme dividers are removed; lemma/morph/id/n/type attributes and all non-KJV <note> elements (including CC BY 4.0/editorial apparatus) are discarded. Raw morphhb XML is not stored in the workspace.",
                "byztxt/byzantine-majority-text rp2018-2023 is CC0 1.0 Universal / public domain; only the 27 canonical NT CSV files are used; auxiliary PA.csv and ACT24.csv are ignored.",
                "byztxt/greektext-scrivener README states 'Public Domain. Copy freely.'; only exactly 4 supplemental KJV verses (Luke 17:36; Acts 8:37, 15:34, 24:7) are used.",
                "OT Nehemiah 7:68 is the only OT KJV verse absent from the mapped WLC text; it is supplied from the public-domain WLC Hebrew of Ezra 2:66.",
            ],
        },
    }


def write_json(path: Path, obj: dict) -> None:
    path.write_text(
        json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def write_sha256sums() -> None:
    rel_paths = [
        "scripts/fetch_sources.py",
        "sources/README.md",
        "sources/source_summary.json",
        "sources/source_text.json",
        "sources/upstream_checksums.json",
    ]
    lines = []
    for rel in rel_paths:
        p = REPO_ROOT / rel
        if not p.is_file():
            print(f"[warn] SHA256SUMS: missing {rel} (skipping)", file=sys.stderr)
            continue
        lines.append(f"{sha256_file(p)}  {rel}")
    (SOURCES_DIR / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> int:
    SOURCES_DIR.mkdir(parents=True, exist_ok=True)

    morphhb_dir = ensure_repo(
        "morphhb",
        MORPHHB_CLONE_URL,
        MORPHHB_COMMIT,
        [Path("/tmp/t189_morphhb"), CACHE_ROOT / "morphhb"],
        CACHE_ROOT / "morphhb",
    )
    byz_dir = ensure_repo(
        "byzantine-majority-text",
        BYZ_CLONE_URL,
        BYZ_COMMIT,
        [Path("/tmp/t189_byz"), CACHE_ROOT / "byzantine-majority-text"],
        CACHE_ROOT / "byzantine-majority-text",
    )
    scriv_dir = ensure_repo(
        "greektext-scrivener",
        SCRIV_CLONE_URL,
        SCRIV_COMMIT,
        [Path("/tmp/t189_scriv"), CACHE_ROOT / "greektext-scrivener"],
        CACHE_ROOT / "greektext-scrivener",
    )

    repo_dirs = {"morphhb": morphhb_dir, "byz": byz_dir, "scriv": scriv_dir}
    checksums_path = SOURCES_DIR / "upstream_checksums.json"
    if checksums_path.is_file():
        existing = json.loads(checksums_path.read_text(encoding="utf-8"))
        checked = verify_recorded_upstream_hashes(existing, repo_dirs)
        print(f"[verify] recorded upstream hashes verified: {checked} files")
    else:
        print("[verify] no existing upstream_checksums.json; generating fresh record")

    inventory = build_upstream_inventory(morphhb_dir, byz_dir, scriv_dir)

    print("[extract] WLC (morphhb) ...")
    wlc_data = extract_wlc_books(morphhb_dir)

    print("[extract] RP rp2018-2023 NT (byztxt) ...")
    byz_data = extract_byz_nt(byz_dir)

    print("[extract] Scrivener 1894 TR supplement (4 verses) ...")
    scriv_beta = verify_scriv_specials(scriv_dir)

    print("[build] composing canonical KJV versification ...")
    books, special_alignments = build_source_text(wlc_data, byz_data, scriv_beta)

    generated_at = now_utc()
    doc = {
        "schema_version": 1,
        "generated_at": generated_at,
        "special_alignments": special_alignments,
        "books": books,
    }
    verify_source_text(doc)
    print("[verify] source_text assertions passed: 66 books, 1189 chapters, 31102 verses")

    inventory["generated_at"] = generated_at
    summary = build_summary(doc, inventory)

    write_json(SOURCES_DIR / "source_text.json", doc)
    write_json(SOURCES_DIR / "upstream_checksums.json", inventory)
    write_json(SOURCES_DIR / "source_summary.json", summary)
    write_sha256sums()

    st_path = SOURCES_DIR / "source_text.json"
    print(
        f"[write] {st_path} ({st_path.stat().st_size} bytes, "
        f"sha256={sha256_file(st_path)})"
    )
    print(
        f"[write] {SOURCES_DIR / 'upstream_checksums.json'} "
        f"({sum(len(u['files']) for u in inventory['upstreams'])} upstream files)"
    )
    print(f"[write] {SOURCES_DIR / 'source_summary.json'}")
    print(f"[write] {SOURCES_DIR / 'SHA256SUMS'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
