#!/usr/bin/env python3
"""Independent structural and integrity validator for T-189 deliverables.

Usage:
    python3 scripts/validate.py [--root DIR] [--allow-incomplete] [--json] [--quiet]
    python3 scripts/validate.py --book 01-genesis --chapter 29

The default mode is strict: exit status 0 only when every canonical
book/chapter/verse, source provenance file, progress record and audit state is
present and valid.

--allow-incomplete checks every artefact that already exists, reports missing
or pending items, and still fails on malformed present artefacts (and on any
present source violation).

Python 3.13 standard library only.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

# ---------------------------------------------------------------------------
# Canonical canon (KJV / Protestant 66-book order)
# ---------------------------------------------------------------------------
# (order, slug, display name, testament, chapters, verses)
# NOTE: 1 Timothy = 6 chapters / 113 verses and 2 Timothy = 4 / 83 in the KJV.
# The task brief accidentally listed 66 and 52 for those two books; correcting
# them makes NT = 7,957, OT = 23,145, total = 31,102, chapters = 1,189.
CANONICAL_BOOKS: list[tuple[int, str, str, str, int, int]] = [
    (1, "01-genesis", "Genesis", "OT", 50, 1533),
    (2, "02-exodus", "Exodus", "OT", 40, 1213),
    (3, "03-leviticus", "Leviticus", "OT", 27, 859),
    (4, "04-numbers", "Numbers", "OT", 36, 1288),
    (5, "05-deuteronomy", "Deuteronomy", "OT", 34, 959),
    (6, "06-joshua", "Joshua", "OT", 24, 658),
    (7, "07-judges", "Judges", "OT", 21, 618),
    (8, "08-ruth", "Ruth", "OT", 4, 85),
    (9, "09-1-samuel", "1 Samuel", "OT", 31, 810),
    (10, "10-2-samuel", "2 Samuel", "OT", 24, 695),
    (11, "11-1-kings", "1 Kings", "OT", 22, 816),
    (12, "12-2-kings", "2 Kings", "OT", 25, 719),
    (13, "13-1-chronicles", "1 Chronicles", "OT", 29, 942),
    (14, "14-2-chronicles", "2 Chronicles", "OT", 36, 822),
    (15, "15-ezra", "Ezra", "OT", 10, 280),
    (16, "16-nehemiah", "Nehemiah", "OT", 13, 406),
    (17, "17-esther", "Esther", "OT", 10, 167),
    (18, "18-job", "Job", "OT", 42, 1070),
    (19, "19-psalms", "Psalms", "OT", 150, 2461),
    (20, "20-proverbs", "Proverbs", "OT", 31, 915),
    (21, "21-ecclesiastes", "Ecclesiastes", "OT", 12, 222),
    (22, "22-song-of-solomon", "Song of Solomon", "OT", 8, 117),
    (23, "23-isaiah", "Isaiah", "OT", 66, 1292),
    (24, "24-jeremiah", "Jeremiah", "OT", 52, 1364),
    (25, "25-lamentations", "Lamentations", "OT", 5, 154),
    (26, "26-ezekiel", "Ezekiel", "OT", 48, 1273),
    (27, "27-daniel", "Daniel", "OT", 12, 357),
    (28, "28-hosea", "Hosea", "OT", 14, 197),
    (29, "29-joel", "Joel", "OT", 3, 73),
    (30, "30-amos", "Amos", "OT", 9, 146),
    (31, "31-obadiah", "Obadiah", "OT", 1, 21),
    (32, "32-jonah", "Jonah", "OT", 4, 48),
    (33, "33-micah", "Micah", "OT", 7, 105),
    (34, "34-nahum", "Nahum", "OT", 3, 47),
    (35, "35-habakkuk", "Habakkuk", "OT", 3, 56),
    (36, "36-zephaniah", "Zephaniah", "OT", 3, 53),
    (37, "37-haggai", "Haggai", "OT", 2, 38),
    (38, "38-zechariah", "Zechariah", "OT", 14, 211),
    (39, "39-malachi", "Malachi", "OT", 4, 55),
    (40, "40-matthew", "Matthew", "NT", 28, 1071),
    (41, "41-mark", "Mark", "NT", 16, 678),
    (42, "42-luke", "Luke", "NT", 24, 1151),
    (43, "43-john", "John", "NT", 21, 879),
    (44, "44-acts", "Acts", "NT", 28, 1007),
    (45, "45-romans", "Romans", "NT", 16, 433),
    (46, "46-1-corinthians", "1 Corinthians", "NT", 16, 437),
    (47, "47-2-corinthians", "2 Corinthians", "NT", 13, 257),
    (48, "48-galatians", "Galatians", "NT", 6, 149),
    (49, "49-ephesians", "Ephesians", "NT", 6, 155),
    (50, "50-philippians", "Philippians", "NT", 4, 104),
    (51, "51-colossians", "Colossians", "NT", 4, 95),
    (52, "52-1-thessalonians", "1 Thessalonians", "NT", 5, 89),
    (53, "53-2-thessalonians", "2 Thessalonians", "NT", 3, 47),
    (54, "54-1-timothy", "1 Timothy", "NT", 6, 113),
    (55, "55-2-timothy", "2 Timothy", "NT", 4, 83),
    (56, "56-titus", "Titus", "NT", 3, 46),
    (57, "57-philemon", "Philemon", "NT", 1, 25),
    (58, "58-hebrews", "Hebrews", "NT", 13, 303),
    (59, "59-james", "James", "NT", 5, 108),
    (60, "60-1-peter", "1 Peter", "NT", 5, 105),
    (61, "61-2-peter", "2 Peter", "NT", 3, 61),
    (62, "62-1-john", "1 John", "NT", 5, 105),
    (63, "63-2-john", "2 John", "NT", 1, 13),
    (64, "64-3-john", "3 John", "NT", 1, 14),
    (65, "65-jude", "Jude", "NT", 1, 25),
    (66, "66-revelation", "Revelation", "NT", 22, 404),
]

BOOK_BY_SLUG = {b[1]: b for b in CANONICAL_BOOKS}
BOOK_BY_NAME = {b[2].lower(): b for b in CANONICAL_BOOKS}
BOOK_BY_ORDER = {b[0]: b for b in CANONICAL_BOOKS}
SLUG_BY_INDEX = {b[1]: b for b in CANONICAL_BOOKS}

EXPECTED_BOOKS = 66
EXPECTED_CHAPTERS = 1189
EXPECTED_VERSES = 31102
EXPECTED_OT_BOOKS = 39
EXPECTED_NT_BOOKS = 27
EXPECTED_OT_VERSES = 23145
EXPECTED_NT_VERSES = 7957

EXPECTED_TRANSLATOR = "opencode/deepseek-v4.1-flash-free"
EXPECTED_AUDITOR = "openrouter/openrouter/free"
# Original pipeline models, historical auditor models, and Grok Bot roles.
ALLOWED_TRANSLATORS = frozenset({EXPECTED_TRANSLATOR, "Writer"})
ALLOWED_AUDITORS = frozenset({EXPECTED_AUDITOR, "opencode/nemotron-3.5-super-vl-free", "Editor"})

# Special KJV verses that are absent from some original-language manuscripts
# and must be supplied from documented supplemental references.
SPECIAL_VERSES: dict[tuple[str, int, int], tuple[re.Pattern[str], str]] = {
    ("16-nehemiah", 7, 68): (
        re.compile(r"ezra[\s.]*2[\s.:]*66", re.I),
        "Ezra 2:66 (WLC Hebrew parallel)",
    ),
    ("42-luke", 17, 36): (
        re.compile(
            r"(?:scrivener|textus\s+receptus|\btr\b|byzantine|majority|kjv|supplement"
            r"|matt(?:hew)?[\s.]*24[\s.:]*40)",
            re.I,
        ),
        "Scrivener 1894 TR / supplemental reference (Matthew 24:40 parallel)",
    ),
    ("44-acts", 8, 37): (
        re.compile(r"(?:\btr\b|textus\s+receptus|scrivener|byzantine|majority|kjv|supplement)", re.I),
        "Scrivener 1894 TR / Textus Receptus supplemental reference",
    ),
    ("44-acts", 15, 34): (
        re.compile(r"(?:\btr\b|textus\s+receptus|scrivener|byzantine|majority|kjv|supplement)", re.I),
        "Scrivener 1894 TR / Textus Receptus supplemental reference",
    ),
    ("44-acts", 24, 7): (
        re.compile(r"(?:\btr\b|textus\s+receptus|scrivener|byzantine|majority|kjv|supplement)", re.I),
        "Scrivener 1894 TR / Textus Receptus supplemental reference",
    ),
}

# ---------------------------------------------------------------------------
# Text checks
# ---------------------------------------------------------------------------
HEBREW_RE = re.compile(r"[\u0590-\u05FF\uFB1D-\uFB4F]")
GREEK_RE = re.compile(r"[\u0370-\u03FF\u1F00-\u1FFF]")
OTHER_SCRIPT_RE = re.compile(
    r"[\u0400-\u052F\u0600-\u06FF\u0700-\u074F\u0900-\u097F"
    r"\u0E00-\u0E7F\u3040-\u30FF\u3400-\u4DBF\u4E00-\u9FFF"
    r"\uAC00-\uD7AF\uF900-\uFAFF]"
)
ENGLISH_LETTER_RE = re.compile(r"[A-Za-z]")

# (code, compiled regular expression, human message)
BANNED_TRANSLATION_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    ("markdown_fence", re.compile(r"```"), "contains markdown code fence"),
    ("markdown_backtick", re.compile(r"`"), "contains backtick markup"),
    ("markdown_heading", re.compile(r"^\s*#"), "contains markdown heading"),
    ("markdown_bullet", re.compile(r"^\s*(?:[-*+]\s+|•\s*)"), "contains markdown bullet list"),
    ("markdown_blockquote", re.compile(r"^\s*>"), "contains markdown blockquote"),
    ("markdown_bold", re.compile(r"\*\*"), "contains markdown bold markup"),
    ("bracket_note", re.compile(r"[\[\]{}]"), "contains bracket/brace translator note"),
    (
        "leading_verse_number",
        re.compile(r"^\s*(?:verse\s+)?\d+\s*[.:)\]]\s*", re.I),
        "contains leading verse number/list marker",
    ),
    ("chatter_as_an_ai", re.compile(r"\bas an ai\b", re.I), "contains model chatter ('As an AI')"),
    ("chatter_sorry", re.compile(r"\bi(?:'m| am)\s+sorry\b", re.I), "contains model apology"),
    ("chatter_here_is", re.compile(r"\bhere\s+is\b", re.I), "contains model chatter ('Here is')"),
    ("chatter_heres_the", re.compile(r"\bhere's\s+the\b", re.I), "contains model chatter (\"Here's the\")"),
    ("meta_translation", re.compile(r"\btranslation\s*:", re.I), "contains 'Translation:' meta marker"),
    ("meta_note", re.compile(r"\bnote\s*:", re.I), "contains 'Note:' meta marker"),
    ("meta_commentary", re.compile(r"\bcommentary\s*:", re.I), "contains 'Commentary:' meta marker"),
    ("meta_json", re.compile(r"\bjson\b", re.I), "contains JSON meta marker"),
    ("meta_verse_issues", re.compile(r"\bverse_issues\b", re.I), "contains verse_issues meta marker"),
    ("meta_verdict", re.compile(r"\bverdict\b", re.I), "contains verdict meta marker"),
    ("marker_kjv", re.compile(r"\bkjv\b", re.I), "contains KJV marker"),
    ("marker_wlc", re.compile(r"\bwlc\b", re.I), "contains WLC marker"),
    (
        "model_name",
        re.compile(r"\b(?:opencode|deepseek|openrouter)\b", re.I),
        "contains model/provider name",
    ),
    ("markup_html", re.compile(r"[<>]"), "contains HTML/angle markup"),
]

SOURCE_BANNED_CHARS_RE = re.compile(r"[<>{}\[\]/\\`*&]")
SOURCE_LATIN_RE = re.compile(r"[A-Za-z]")
SOURCE_NEWLINE_RE = re.compile(r"[\r\n\t]")

HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
ISO_DATE_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?"
    r"(?:Z|[+-]\d{2}:?\d{2})?)?$"
)


def norm_ws(s: str) -> str:
    return " ".join(s.split())


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.stats: dict[str, int] = {
            "books_present": 0,
            "books_verified": 0,
            "chapters_present": 0,
            "chapters_verified": 0,
            "verses_present": 0,
            "verses_verified": 0,
        }

    def err(self, code: str, path: str, message: str) -> None:
        if path:
            self.errors.append(f"[{code}] {path}: {message}")
        else:
            self.errors.append(f"[{code}] {message}")

    def warn(self, code: str, path: str, message: str) -> None:
        if path:
            self.warnings.append(f"[{code}] {path}: {message}")
        else:
            self.warnings.append(f"[{code}] {message}")


def load_json(path: Path, rep: Report, code: str) -> object | None:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        rep.err(code, str(path), f"cannot read file: {exc}")
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        rep.err(code, str(path), f"not valid UTF-8: {exc}")
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        rep.err(code, str(path), f"invalid JSON: {exc}")
        return None


def is_int(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def is_nonempty_str(v: object) -> bool:
    return isinstance(v, str) and bool(v.strip())


def check_iso_date(value: str, rep: Report, code: str, path: str, field: str) -> None:
    if not isinstance(value, str) or not value.strip():
        rep.err(code, path, f"{field} must be a non-empty timestamp string")
        return
    if ISO_DATE_RE.match(value):
        try:
            _dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            rep.err(code, path, f"{field} is not a valid ISO timestamp: {value!r}")
        return
    try:
        _dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        rep.err(code, path, f"{field} is not a valid ISO timestamp: {value!r}")


def validate_verse_quality(text: object, path: str, rep: Report) -> None:
    if not isinstance(text, str):
        rep.err("verse_text_type", path, f"verse text is not a string: {type(text).__name__}")
        return
    if text == "":
        rep.err("verse_empty", path, "verse text is empty")
        return
    if len(text.strip()) < 2:
        rep.err("verse_too_short", path, f"verse text shorter than 2 characters: {text!r}")
    if text != text.strip():
        rep.err("verse_whitespace", path, "verse text has leading/trailing whitespace")
    if "\n" in text or "\r" in text:
        rep.err("verse_newline", path, "verse text contains newline")
    if "\t" in text:
        rep.err("verse_tab", path, "verse text contains tab")
    for ch in text:
        o = ord(ch)
        if o < 32 or o == 127:
            rep.err("verse_control", path, f"verse text contains control character U+{o:04X}")
            break
        if ch in ("\u200b", "\u200c", "\u200d", "\ufeff", "\ufffd"):
            rep.err("verse_control", path, f"verse text contains suspicious character U+{o:04X}")
            break
    if HEBREW_RE.search(text):
        rep.err("verse_hebrew_leak", path, "verse text contains Hebrew/Aramaic script characters")
    if GREEK_RE.search(text):
        rep.err("verse_greek_leak", path, "verse text contains Greek script characters")
    if OTHER_SCRIPT_RE.search(text):
        rep.err("verse_non_english_script", path, "verse text contains non-English script characters")
    if not ENGLISH_LETTER_RE.search(text):
        rep.err("verse_no_english", path, "verse text contains no Latin/English letters")
    # Bare leading verse numbers ("1 In the beginning"); align with pipeline.
    m = re.match(r"^\s*(\d{1,3})\s+", text)
    if m and int(m.group(1)) <= 200 and not re.match(r"^\s*(?:verse\s+)?\d+\s*[.:)\]]\s*", text, re.I):
        rep.err("leading_verse_number", path, "contains leading verse number/list marker")
    for code, rx, msg in BANNED_TRANSLATION_PATTERNS:
        if rx.search(text):
            rep.err(code, path, msg)
    # Ban obviously non-English Strong's/morpheme markers.
    if re.search(r"\b[GH]\d{2,5}\b", text):
        rep.err("source_transliteration_marker", path, "verse text contains Strong's/morpheme-style marker")


# ---------------------------------------------------------------------------
# Canonical source validation
# ---------------------------------------------------------------------------
def canonical_slug_from_source_book(book: object) -> str | None:
    if isinstance(book, str):
        key = book.strip().lower()
        if key in BOOK_BY_SLUG:
            return key
        if key in BOOK_BY_NAME:
            return BOOK_BY_NAME[key][1]
        return None
    if not isinstance(book, dict):
        return None
    for field in ("slug", "id", "book", "name"):
        val = book.get(field)
        if isinstance(val, str):
            key = val.strip().lower()
            if key in BOOK_BY_SLUG:
                return key
            if key in BOOK_BY_NAME:
                return BOOK_BY_NAME[key][1]
    return None


def extract_refs_text(refs: object) -> str | None:
    """Return textual representation of source_refs, or None when invalid/empty."""
    if isinstance(refs, str):
        return refs.strip() if refs.strip() else None
    if isinstance(refs, list):
        if not refs:
            return None
        parts: list[str] = []
        for r in refs:
            if isinstance(r, str) and r.strip():
                parts.append(r.strip())
            elif isinstance(r, dict) and r:
                parts.append(json.dumps(r, ensure_ascii=False, sort_keys=True))
            else:
                return None
        return " | ".join(parts) if parts else None
    if isinstance(refs, dict) and refs:
        return json.dumps(refs, ensure_ascii=False, sort_keys=True)
    return None


def extract_chapters(node: object) -> list[tuple[int, object]] | None:
    if isinstance(node, list):
        out: list[tuple[int, object]] = []
        for item in node:
            if isinstance(item, dict):
                ch = item.get("chapter")
                if is_int(ch):
                    out.append((ch, item))
                elif isinstance(ch, str) and ch.isdigit():
                    out.append((int(ch), item))
                else:
                    return None
            elif is_int(item):
                out.append((item, item))
            else:
                return None
        return out
    if isinstance(node, dict):
        out = []
        for k, v in node.items():
            if isinstance(k, str) and k.isdigit():
                out.append((int(k), v))
            elif is_int(k):
                out.append((k, v))
            else:
                return None
        return out
    return None


def extract_chapter_verses(chapter_node: object) -> list[object] | None:
    if isinstance(chapter_node, dict):
        verses = chapter_node.get("verses")
    else:
        verses = chapter_node
    if isinstance(verses, list):
        return verses
    if isinstance(verses, dict):
        out: list[object] = []
        for k, v in verses.items():
            if isinstance(k, str) and k.isdigit():
                out.append({"verse": int(k), "text": v} if isinstance(v, str) else {"verse": int(k), **v} if isinstance(v, dict) else v)
            elif is_int(k):
                out.append({"verse": k, "text": v} if isinstance(v, str) else {"verse": k, **v} if isinstance(v, dict) else v)
            else:
                return None
        return out
    return None


def parse_verse_node(node: object) -> tuple[int | None, object, str | None, object]:
    """Return (verse_num, text, refs_text, raw_refs)."""
    if isinstance(node, dict):
        v = node.get("verse")
        if isinstance(v, str) and v.isdigit():
            v = int(v)
        text = node.get("text")
        raw_refs = node.get("source_refs")
        return (v if is_int(v) else None), text, extract_refs_text(raw_refs), raw_refs
    return None, None, None, None


def validate_source_text(path: Path, root: Path, rep: Report, strict: bool) -> dict[tuple[str, int], list[int]]:
    """Validate sources/source_text.json and return chapter->verse-num index."""
    index: dict[tuple[str, int], list[int]] = {}
    if not path.exists():
        if strict:
            rep.err("source_missing", "sources/source_text.json", "required source text file is missing")
        return index
    obj = load_json(path, rep, "source_json")
    if obj is None:
        return index
    if not isinstance(obj, dict):
        rep.err("source_schema", "sources/source_text.json", "root must be a JSON object")
        return index
    books_node = obj.get("books", obj.get("source_text"))
    if books_node is None and any(k in BOOK_BY_SLUG for k in obj):
        # Root itself keyed by canonical slug.
        books_node = obj
    if isinstance(books_node, list):
        book_items: list[tuple[str | None, object]] = [(None, b) for b in books_node]
    elif isinstance(books_node, dict):
        book_items = [(k, v) for k, v in books_node.items()]
    else:
        rep.err("source_schema", "sources/source_text.json", "missing 'books' list/object")
        return index

    seen_slugs: list[str] = []
    total_chapters = 0
    total_verses = 0
    special_seen: dict[tuple[str, int, int], tuple[str | None, object]] = {}

    for pos, (dict_key, book_node) in enumerate(book_items, start=1):
        slug: str | None = None
        if dict_key is not None:
            key = str(dict_key).strip().lower()
            if key in BOOK_BY_SLUG:
                slug = key
            elif key in BOOK_BY_NAME:
                slug = BOOK_BY_NAME[key][1]
        if slug is None:
            slug = canonical_slug_from_source_book(book_node)
        if slug is None:
            rep.err("source_book_slug", "sources/source_text.json", f"unrecognized book entry at position {pos}")
            continue
        if slug in seen_slugs:
            rep.err("source_book_duplicate", "sources/source_text.json", f"duplicate book {slug}")
            continue
        seen_slugs.append(slug)
        canon = BOOK_BY_SLUG[slug]
        order, cslug, cname, testament, cch, cverses = canon
        bpath = f"sources/source_text.json#books/{slug}"
        if not isinstance(book_node, dict):
            rep.err("source_book_schema", bpath, "book entry must be an object")
            continue
        if pos != order:
            rep.err("source_book_order", bpath, f"book at position {pos}, expected canonical order {order}")
        if "order" in book_node and book_node.get("order") != order:
            rep.err("source_book_order", bpath, f"order field {book_node.get('order')!r} != canonical {order}")
        for field, expected in (("slug", cslug), ("name", cname), ("testament", testament)):
            if field in book_node and book_node.get(field) != expected:
                if field == "testament" and isinstance(book_node.get(field), str) and book_node[field].upper() in (
                    "OLD TESTAMENT", "NEW TESTAMENT"
                ) and book_node[field].upper().replace("OLD ", "").replace("NEW ", "") == testament:
                    continue
                rep.err("source_book_meta", bpath, f"{field}={book_node.get(field)!r} != {expected!r}")
        chapters_node = book_node.get("chapters")
        chapters = extract_chapters(chapters_node)
        if chapters is None:
            rep.err("source_chapters_schema", bpath, "missing/invalid chapters list or mapping")
            continue
        if len(chapters) != cch:
            rep.err("source_chapter_count", bpath, f"has {len(chapters)} chapters, expected {cch}")
        book_verses = 0
        for expected_ch, (ch_num, ch_node) in enumerate(chapters, start=1):
            if ch_num != expected_ch:
                rep.err(
                    "source_chapter_sequence",
                    f"{bpath}/chapters",
                    f"chapter at position {expected_ch} has number {ch_num} (must be contiguous 1..{cch})",
                )
            verses_raw = extract_chapter_verses(ch_node)
            if verses_raw is None:
                rep.err("source_verses_schema", f"{bpath}/{ch_num}", "missing/invalid verses list")
                continue
            if len(verses_raw) == 0:
                rep.err("source_chapter_empty", f"{bpath}/{ch_num}", "chapter has no verses")
            verse_nums: list[int] = []
            for vpos, vnode in enumerate(verses_raw, start=1):
                vnum, text, refs_text, raw_refs = parse_verse_node(vnode)
                vpath = f"sources/source_text.json#{slug}/{ch_num}:{vnum if vnum is not None else vpos}"
                if vnum is None:
                    rep.err("source_verse_number", vpath, "missing/integer verse number")
                    continue
                if vnum != vpos:
                    rep.err(
                        "source_verse_sequence",
                        f"{bpath}/{ch_num}",
                        f"verse at position {vpos} has number {vnum} (must be contiguous from 1)",
                    )
                if vnum in verse_nums:
                    rep.err("source_verse_duplicate", vpath, "duplicate verse number")
                verse_nums.append(vnum)
                if not isinstance(text, str) or not text.strip():
                    rep.err("source_verse_empty", vpath, "empty or non-string verse text")
                else:
                    if text != text.strip():
                        rep.err("source_verse_whitespace", vpath, "verse text has leading/trailing whitespace")
                    if SOURCE_NEWLINE_RE.search(text):
                        rep.err("source_verse_newline", vpath, "verse text contains newline/tab")
                    if SOURCE_BANNED_CHARS_RE.search(text):
                        rep.err("source_markup", vpath, "verse text contains markup/brace/morpheme characters")
                    if SOURCE_LATIN_RE.search(text):
                        rep.err("source_note_or_markup", vpath, "verse text contains Latin/English letters (note/markup/morpheme?)")
                    if "\ufffd" in text:
                        rep.err("source_encoding", vpath, "verse text contains replacement character")
                    if testament == "OT":
                        if not HEBREW_RE.search(text):
                            rep.err("source_original_script", vpath, "OT verse contains no Hebrew/Aramaic characters")
                    else:
                        if not GREEK_RE.search(text):
                            rep.err("source_original_script", vpath, "NT verse contains no Greek characters")
                if refs_text is None:
                    rep.err("source_refs_empty", vpath, "missing/empty source_refs")
                if (slug, ch_num, vnum) in SPECIAL_VERSES:
                    special_seen[(slug, ch_num, vnum)] = (refs_text, raw_refs)
                book_verses += 1
            index[(slug, ch_num)] = verse_nums
            total_chapters += 1
        total_verses += book_verses
        if book_verses != cverses:
            rep.err("source_verse_count", bpath, f"has {book_verses} verses, expected {cverses}")

    if len(book_items) != EXPECTED_BOOKS:
        rep.err("source_book_count", "sources/source_text.json", f"has {len(book_items)} book entries, expected {EXPECTED_BOOKS}")
    missing_slugs = [b[1] for b in CANONICAL_BOOKS if b[1] not in seen_slugs]
    if missing_slugs:
        rep.err(
            "source_books_missing",
            "sources/source_text.json",
            f"missing {len(missing_slugs)} canonical books: {', '.join(missing_slugs[:8])}"
            + (" ..." if len(missing_slugs) > 8 else ""),
        )
    extra_slugs = [s for s in seen_slugs if s not in BOOK_BY_SLUG]
    if extra_slugs:
        rep.err("source_books_extra", "sources/source_text.json", f"unexpected books: {', '.join(extra_slugs[:8])}")
    if total_chapters != EXPECTED_CHAPTERS:
        rep.err(
            "source_total_chapters",
            "sources/source_text.json",
            f"total chapters {total_chapters}, expected {EXPECTED_CHAPTERS}",
        )
    if total_verses != EXPECTED_VERSES:
        rep.err(
            "source_total_verses",
            "sources/source_text.json",
            f"total verses {total_verses}, expected {EXPECTED_VERSES}",
        )

    # Verify special KJV verses and their supplemental source references.
    for key, (rx, expected_desc) in SPECIAL_VERSES.items():
        if key not in special_seen:
            rep.err(
                "source_special_verse_missing",
                "sources/source_text.json",
                f"special verse {key[0]} {key[1]}:{key[2]} missing",
            )
            continue
        refs_text, _raw = special_seen[key]
        if not refs_text or not rx.search(refs_text):
            rep.err(
                "source_special_ref",
                f"sources/source_text.json#{key[0]}/{key[1]}:{key[2]}",
                f"source_refs {refs_text!r} lacks expected supplemental reference ({expected_desc})",
            )
    return index


def validate_sources(root: Path, rep: Report, strict: bool, source_index: dict[tuple[str, int], list[int]]) -> None:
    sources = root / "sources"
    if not sources.is_dir():
        if strict:
            rep.err("sources_dir_missing", "sources", "required sources/ directory is missing")
        return

    # README
    readme = sources / "README.md"
    if not readme.exists():
        if strict:
            rep.err("sources_readme_missing", "sources/README.md", "required file missing")
    else:
        try:
            content = readme.read_text(encoding="utf-8")
            if not content.strip():
                rep.err("sources_readme_empty", "sources/README.md", "file is empty")
        except (OSError, UnicodeDecodeError) as exc:
            rep.err("sources_readme_read", "sources/README.md", f"cannot read: {exc}")

    # SHA256SUMS
    sums_path = sources / "SHA256SUMS"
    if not sums_path.exists():
        if strict:
            rep.err("sources_sha256sums_missing", "sources/SHA256SUMS", "required checksum manifest missing")
    else:
        try:
            text = sums_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            text = ""
            rep.err("sources_sha256sums_read", "sources/SHA256SUMS", f"cannot read: {exc}")
        entries = 0
        for lineno, raw_line in enumerate(text.splitlines(), start=1):
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            m = re.match(r"^([0-9a-fA-F]{64})\s+([* ]?)(.+)$", line)
            if not m:
                rep.err(
                    "sources_sha256sums_format",
                    f"sources/SHA256SUMS:{lineno}",
                    "line is not sha256sum-compatible (<64-hex>  <file>)",
                )
                continue
            expected_hash, star, filename = m.group(1).lower(), m.group(2), m.group(3).strip()
            if star == " ":
                filename = filename.lstrip()
            entries += 1
            candidates = [sources / filename]
            if not filename.startswith("sources/"):
                candidates.append(root / filename)
            if filename.startswith("sources/"):
                candidates.append(root / filename)
            target = next((p for p in candidates if p.is_file()), None)
            if target is None:
                if strict:
                    rep.err(
                        "sources_sha256sums_missing_file",
                        f"sources/SHA256SUMS:{lineno}",
                        f"listed file not found: {filename}",
                    )
                continue
            try:
                actual = hashlib.sha256(target.read_bytes()).hexdigest()
            except OSError as exc:
                rep.err("sources_sha256sums_read_file", str(target), f"cannot hash: {exc}")
                continue
            if actual != expected_hash:
                rep.err(
                    "sources_sha256sums_mismatch",
                    str(target),
                    f"SHA-256 mismatch (manifest {expected_hash}, actual {actual})",
                )
        if entries == 0 and strict:
            rep.err("sources_sha256sums_empty", "sources/SHA256SUMS", "manifest has no checksum entries")

    # Provenance/upstream checksum JSON
    provenance_candidates = [
        p
        for p in sorted(sources.glob("*.json"))
        if p.name != "source_text.json"
    ]
    preferred = sources / "upstream_checksums.json"
    if preferred.is_file():
        provenance = preferred
    else:
        provenance = next(
            (
                p
                for p in provenance_candidates
                if any(tok in p.name.lower() for tok in ("checksum", "provenance", "upstream", "source", "meta"))
            ),
            provenance_candidates[0] if provenance_candidates else None,
        )
    if provenance is None:
        if strict:
            rep.err(
                "sources_provenance_missing",
                "sources/upstream_checksums.json",
                "required provenance/checksum JSON missing (e.g. upstream_checksums.json)",
            )
    else:
        obj = load_json(provenance, rep, "sources_provenance_json")
        if obj is not None and not obj:
            rep.err("sources_provenance_empty", str(provenance.relative_to(root)), "provenance JSON is empty")

    # Contamination checks: no raw XML (MorphHB), no CC BY / non-PD license files.
    for p in sorted(sources.rglob("*")):
        if not p.is_file():
            continue
        rel = str(p.relative_to(root))
        name_lower = p.name.lower()
        if p.suffix.lower() == ".xml" or "morphhb" in name_lower:
            rep.err(
                "sources_raw_morphhb_xml",
                rel,
                "raw XML/MorphHB file must not be stored in sources/",
            )
        is_license_name = name_lower.startswith("license") or name_lower.startswith("copying")
        if is_license_name:
            try:
                content = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                content = ""
            if re.search(r"cc[\s-]*by\b", content, re.I):
                rep.err(
                    "sources_non_pd_license",
                    rel,
                    "sources/ license file contains CC BY (non-public-domain) contamination",
                )


def validate_root_docs(root: Path, rep: Report, strict: bool) -> None:
    lic = root / "LICENSE"
    if not lic.exists():
        if strict:
            rep.err("license_missing", "LICENSE", "root LICENSE file is missing")
    else:
        try:
            text = lic.read_text(encoding="utf-8", errors="replace")
            if "CC0 1.0 Universal" not in text:
                rep.err("license_cc0", "LICENSE", "LICENSE must contain 'CC0 1.0 Universal'")
        except OSError as exc:
            rep.err("license_read", "LICENSE", f"cannot read: {exc}")
    for name in ("README.md", "METHODOLOGY.md"):
        p = root / name
        if not p.exists():
            if strict:
                rep.err("doc_missing", name, "required documentation file is missing")
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
            if not text.strip():
                rep.err("doc_empty", name, "documentation file is empty")
        except OSError as exc:
            rep.err("doc_read", name, f"cannot read: {exc}")


# ---------------------------------------------------------------------------
# Translation state helpers
# ---------------------------------------------------------------------------
def parse_translation_mapping(obj: object) -> dict[int, str] | None:
    if isinstance(obj, dict):
        out: dict[int, str] = {}
        for k, v in obj.items():
            if isinstance(k, str) and k.isdigit():
                ki = int(k)
            elif is_int(k):
                ki = k
            else:
                return None
            if isinstance(v, str):
                out[ki] = v
            elif isinstance(v, dict) and isinstance(v.get("text"), str):
                out[ki] = v["text"]
            else:
                return None
        return out
    if isinstance(obj, list):
        out = {}
        for idx, item in enumerate(obj, start=1):
            if isinstance(item, str):
                out[idx] = item
            elif isinstance(item, dict):
                v = item.get("verse", idx)
                if isinstance(v, str) and v.isdigit():
                    v = int(v)
                if not is_int(v) or not isinstance(item.get("text"), str):
                    return None
                out[v] = item["text"]
            else:
                return None
        return out
    return None


def translation_digest(translation_obj: object) -> str:
    """Canonical SHA-256 convention, aligned with scripts/pipeline.py.

    pipeline.translation_sha256() computes:
        sha256(json.dumps(translation, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":")).encode("utf-8"))
    We require this exact convention in strict validation.  (The helper returns
    a set for call-site compatibility with pre-pipeline drafts.)
    """
    try:
        canonical = json.dumps(
            translation_obj,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    except (TypeError, ValueError):
        return ""
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def canonical_hash_candidates(translation_obj: object, raw_bytes: bytes) -> set[str]:
    digest = translation_digest(translation_obj)
    return {digest} if digest else set()


def extract_flag(audit: dict, flags: object, key: str) -> object | None:
    if key in audit:
        return audit.get(key)
    alt = key[:-3] if key.endswith("_ok") else key
    if key in audit:
        return audit[key]
    if isinstance(flags, dict):
        if key in flags:
            return flags[key]
        if alt in flags:
            return flags[alt]
    return None


def blocking_issues(audit: dict) -> list[str]:
    out: list[str] = []
    candidates: list[object] = []
    if "issues" in audit:
        candidates.append(audit.get("issues"))
    if "verse_issues" in audit:
        candidates.append(audit.get("verse_issues"))
    if isinstance(audit.get("flags"), dict):
        fi = audit["flags"].get("issues")
        if fi is not None:
            candidates.append(fi)

    def inspect(item: object, where: str) -> None:
        if isinstance(item, list):
            for i, sub in enumerate(item):
                inspect(sub, f"{where}[{i}]")
            return
        if isinstance(item, dict):
            for k in ("verse_issues", "chapter_issues", "issues"):
                if k in item:
                    inspect(item[k], f"{where}.{k}")
            sev = item.get("severity", item.get("level", item.get("priority")))
            if isinstance(sev, str) and sev.strip().lower() in ("critical", "major"):
                out.append(f"{where}: severity={sev}")
            elif sev is None and any(k in item for k in ("issue", "verse", "suggested_fix")):
                # Pipeline defaults missing issue severity to "major".
                out.append(f"{where}: unspecified severity defaults to major")
            if item.get("blocking") is True or item.get("fatal") is True:
                out.append(f"{where}: blocking issue")
            return
        if isinstance(item, str):
            low = item.strip().lower()
            if low.startswith("critical") or low.startswith("major"):
                out.append(f"{where}: {item[:80]}")

    for c in candidates:
        inspect(c, "issues")
    return out


def validate_state(
    root: Path,
    rep: Report,
    strict: bool,
    source_index: dict[tuple[str, int], list[int]],
    book_chapter_data: dict[tuple[str, int], dict],
    actual_books: dict[str, dict],
    only: tuple[str, int] | None = None,
) -> None:
    trans_root = root / ".state" / "translations"
    audit_root = root / ".state" / "audits"
    trans_exists = trans_root.is_dir()
    audit_exists = audit_root.is_dir()
    if strict:
        if not trans_exists:
            rep.err("state_translations_missing", ".state/translations", "required state directory missing")
        if not audit_exists:
            rep.err("state_audits_missing", ".state/audits", "required state directory missing")
    if not trans_exists and not audit_exists and not strict:
        return

    # Detect unexpected state files.
    for label, base in (("translation", trans_root), ("audit", audit_root)):
        if not base.is_dir():
            continue
        for slug_dir in sorted(base.iterdir()):
            if not slug_dir.is_dir():
                continue
            if only is not None and slug_dir.name != only[0]:
                continue
            if slug_dir.name not in BOOK_BY_SLUG:
                rep.err("state_unknown_book", str(slug_dir.relative_to(root)), "state directory for unknown book slug")
                continue
            canon = BOOK_BY_SLUG[slug_dir.name]
            for f in sorted(slug_dir.glob("*.json")):
                stem = f.stem
                # Partial audits and other side files are not chapter audits.
                if label == "audit" and not stem.isdigit():
                    continue
                if only is not None:
                    continue
                if not stem.isdigit() or not (1 <= int(stem) <= canon[4]):
                    rep.err(
                        "state_unknown_chapter",
                        str(f.relative_to(root)),
                        f"state {label} file for non-canonical chapter {stem!r} in {slug_dir.name}",
                    )

    missing_trans: list[str] = []
    missing_audit: list[str] = []
    for order, slug, name, testament, cch, cverses in CANONICAL_BOOKS:
        if only is not None and slug != only[0]:
            continue
        for ch in range(1, cch + 1):
            if only is not None and ch != only[1]:
                continue
            tpath = trans_root / slug / f"{ch}.json"
            apath = audit_root / slug / f"{ch}.json"
            bdata = book_chapter_data.get((slug, ch))
            verified = bool(bdata and bdata.get("verified") is True)
            required_now = strict or verified
            t_exists = tpath.is_file()
            a_exists = apath.is_file()

            if not t_exists and required_now:
                missing_trans.append(f"{slug}/{ch}.json")
            if not a_exists and required_now:
                missing_audit.append(f"{slug}/{ch}.json")
            if not t_exists and not a_exists:
                continue

            expected_verse_nums: list[int] | None
            if (slug, ch) in source_index:
                expected_verse_nums = list(source_index[(slug, ch)])
            elif bdata and isinstance(bdata.get("verses"), dict):
                expected_verse_nums = list(bdata["verses"].keys())
            else:
                expected_verse_nums = None

            translation_map: dict[int, str] | None = None
            translation_raw_obj: object = None
            audit_obj: dict | None = None
            raw_trans_bytes = b""

            if t_exists:
                raw_trans_bytes = tpath.read_bytes() if tpath.exists() else b""
                tobj = load_json(tpath, rep, "state_translation_json")
                if tobj is not None:
                    translation_raw_obj = tobj.get("translation") if isinstance(tobj, dict) else None
                    if not isinstance(tobj, dict):
                        rep.err("state_translation_schema", str(tpath.relative_to(root)), "root must be a JSON object")
                    else:
                        for field in ("book", "chapter", "translation", "model", "created_at"):
                            if field not in tobj:
                                rep.err(
                                    "state_translation_field",
                                    str(tpath.relative_to(root)),
                                    f"missing required field '{field}'",
                                )
                        book_val = tobj.get("book")
                        book_ok = True
                        if isinstance(book_val, dict):
                            bslug = book_val.get("slug")
                            bname = book_val.get("name")
                            border = book_val.get("order")
                            if bslug is not None and bslug != slug:
                                book_ok = False
                            elif bslug is None and isinstance(bname, str) and bname.lower() == name.lower():
                                book_ok = True
                            elif bslug is None and border is not None and border != order:
                                book_ok = False
                            elif bslug is None and bname is None:
                                book_ok = False
                        elif book_val is not None and not (
                            (isinstance(book_val, str) and book_val.lower() in (slug, name.lower()))
                            or (is_int(book_val) and book_val == order)
                        ):
                            book_ok = False
                        if book_val is not None and not book_ok:
                            rep.err(
                                "state_translation_book",
                                str(tpath.relative_to(root)),
                                f"book field {book_val!r} does not match {slug}/{name}",
                            )
                        ch_val = tobj.get("chapter")
                        if ch_val is not None and not (is_int(ch_val) and ch_val == ch):
                            rep.err(
                                "state_translation_chapter",
                                str(tpath.relative_to(root)),
                                f"chapter field {ch_val!r} != {ch}",
                            )
                        if "model" in tobj and not is_nonempty_str(tobj.get("model")):
                            rep.err("state_translation_model", str(tpath.relative_to(root)), "model must be non-empty string")
                        if "created_at" in tobj:
                            check_iso_date(
                                tobj.get("created_at"),
                                rep,
                                "state_translation_created_at",
                                str(tpath.relative_to(root)),
                                "created_at",
                            )
                        tr_raw = tobj.get("translation")
                        translation_map = parse_translation_mapping(tr_raw)
                        if translation_map is None:
                            rep.err(
                                "state_translation_shape",
                                str(tpath.relative_to(root)),
                                "translation must map verse numbers to text strings",
                            )
                        else:
                            if expected_verse_nums is not None:
                                missing = sorted(set(expected_verse_nums) - set(translation_map))
                                extra = sorted(set(translation_map) - set(expected_verse_nums))
                                if missing:
                                    rep.err(
                                        "state_translation_keys",
                                        str(tpath.relative_to(root)),
                                        f"translation missing source verses: {missing[:10]}"
                                        + (" ..." if len(missing) > 10 else ""),
                                    )
                                if extra:
                                    rep.err(
                                        "state_translation_keys",
                                        str(tpath.relative_to(root)),
                                        f"translation has extra verses not in source: {extra[:10]}"
                                        + (" ..." if len(extra) > 10 else ""),
                                    )
                            else:
                                rep.err(
                                    "state_translation_source_unknown",
                                    str(tpath.relative_to(root)),
                                    "cannot verify translation verse keys because source chapter verses are unavailable",
                                ) if strict else None
                            for vnum, txt in translation_map.items():
                                if not isinstance(txt, str) or not txt.strip():
                                    rep.err(
                                        "state_translation_text_empty",
                                        f"{tpath.relative_to(root)}#{vnum}",
                                        "translation verse text is empty",
                                    )

            if a_exists:
                aobj = load_json(apath, rep, "state_audit_json")
                if aobj is not None:
                    if not isinstance(aobj, dict):
                        rep.err("state_audit_schema", str(apath.relative_to(root)), "root must be a JSON object")
                    else:
                        audit_obj = aobj
                        if "chapter" in aobj and not (is_int(aobj.get("chapter")) and aobj.get("chapter") == ch):
                            rep.err(
                                "state_audit_chapter",
                                str(apath.relative_to(root)),
                                f"chapter field {aobj.get('chapter')!r} != {ch}",
                            )
                        if isinstance(aobj.get("book"), dict):
                            bslug = aobj["book"].get("slug")
                            if bslug is not None and bslug != slug:
                                rep.err(
                                    "state_audit_book",
                                    str(apath.relative_to(root)),
                                    f"book.slug {bslug!r} != {slug!r}",
                                )
                        elif "book" in aobj and aobj.get("book") is not None:
                            bval = aobj.get("book")
                            if not (
                                (isinstance(bval, str) and bval.lower() in (slug, name.lower()))
                                or bval == order
                            ):
                                rep.err(
                                    "state_audit_book",
                                    str(apath.relative_to(root)),
                                    f"book field {bval!r} does not match {slug}/{name}",
                                )
                        for field in (
                            "translator_model",
                            "auditor_model",
                            "verdict",
                            "flags",
                            "issues",
                            "translation_sha256",
                        ):
                            if field not in aobj:
                                rep.err(
                                    "state_audit_field",
                                    str(apath.relative_to(root)),
                                    f"missing required field '{field}'",
                                )
                        tmodel = aobj.get("translator_model")
                        amodel = aobj.get("auditor_model")
                        if tmodel is not None and (not isinstance(tmodel, str) or tmodel not in ALLOWED_TRANSLATORS):
                            rep.err(
                                "state_audit_translator_model",
                                str(apath.relative_to(root)),
                                f"translator_model {tmodel!r} is not one of {sorted(ALLOWED_TRANSLATORS)!r}",
                            )
                        if amodel is not None and (not isinstance(amodel, str) or amodel not in ALLOWED_AUDITORS):
                            rep.err(
                                "state_audit_auditor_model",
                                str(apath.relative_to(root)),
                                f"auditor_model {amodel!r} is not one of {sorted(ALLOWED_AUDITORS)!r}",
                            )
                        if isinstance(tmodel, str) and isinstance(amodel, str) and tmodel == amodel:
                            rep.err(
                                "state_audit_models_same",
                                str(apath.relative_to(root)),
                                "translator_model and auditor_model must differ",
                            )
                        verdict = aobj.get("verdict")
                        if verdict is not None and not isinstance(verdict, str):
                            rep.err("state_audit_verdict_type", str(apath.relative_to(root)), "verdict must be a string")
                        flags_val = aobj.get("flags")
                        if flags_val is not None and not isinstance(flags_val, (dict, list)):
                            rep.err("state_audit_flags_type", str(apath.relative_to(root)), "flags must be object or list")
                        issues_val = aobj.get("issues")
                        if issues_val is not None and not isinstance(issues_val, (list, dict)):
                            rep.err("state_audit_issues_type", str(apath.relative_to(root)), "issues must be list or object")

                        # Boolean integrity flags (top-level or under flags).
                        flag_expectations = (
                            ("doctrine_ok", True),
                            ("reverence_ok", True),
                            ("completeness_ok", True),
                            ("additions_removals", False),
                        )
                        must_enforce_audit = required_now
                        for fkey, expected_val in flag_expectations:
                            val = extract_flag(aobj, flags_val, fkey)
                            if val is None:
                                if must_enforce_audit:
                                    rep.err(
                                        "state_audit_flag_missing",
                                        str(apath.relative_to(root)),
                                        f"missing required audit flag '{fkey}'",
                                    )
                                continue
                            if not isinstance(val, bool):
                                rep.err(
                                    "state_audit_flag_type",
                                    str(apath.relative_to(root)),
                                    f"audit flag '{fkey}' must be boolean, got {type(val).__name__}",
                                )
                            elif must_enforce_audit and val is not expected_val:
                                rep.err(
                                    "state_audit_flag_value",
                                    str(apath.relative_to(root)),
                                    f"audit flag '{fkey}' is {val}, expected {expected_val}",
                                )
                            elif verdict == "pass" and val is not expected_val:
                                rep.err(
                                    "state_audit_flag_inconsistent",
                                    str(apath.relative_to(root)),
                                    f"verdict is pass but '{fkey}' is {val} (expected {expected_val})",
                                )

                        if must_enforce_audit:
                            if verdict != "pass":
                                rep.err(
                                    "state_audit_verdict",
                                    str(apath.relative_to(root)),
                                    f"verdict {verdict!r} != 'pass'",
                                )
                        bad = blocking_issues(aobj)
                        if bad and (must_enforce_audit or verdict == "pass"):
                            rep.err(
                                "state_audit_issues_blocking",
                                str(apath.relative_to(root)),
                                f"audit contains critical/major issue(s): {bad[:3]}",
                            )

                        # SHA-256 of canonical translation JSON.
                        digest = aobj.get("translation_sha256")
                        if digest is not None and not (isinstance(digest, str) and HEX64_RE.match(digest)):
                            rep.err(
                                "state_audit_sha_format",
                                str(apath.relative_to(root)),
                                f"translation_sha256 is not a 64-hex SHA-256: {digest!r}",
                            )
                        elif isinstance(digest, str):
                            if translation_map is None:
                                if required_now:
                                    rep.err(
                                        "state_audit_sha_unverifiable",
                                        str(apath.relative_to(root)),
                                        "cannot verify translation_sha256 without valid translation state file",
                                    )
                            else:
                                tr_obj = translation_raw_obj if translation_raw_obj is not None else translation_map
                                cands = canonical_hash_candidates(tr_obj, raw_trans_bytes)
                                if digest.lower() not in cands:
                                    rep.err(
                                        "state_audit_sha_mismatch",
                                        str(apath.relative_to(root)),
                                        "translation_sha256 does not match SHA-256 of canonical translation JSON",
                                    )

            # Cross-check state against book.json chapter metadata/text.
            if bdata:
                if audit_obj is not None:
                    for mfield in ("translator_model", "auditor_model"):
                        av = audit_obj.get(mfield)
                        bv = bdata.get(mfield)
                        if is_nonempty_str(av) and is_nonempty_str(bv) and av != bv:
                            rep.err(
                                "state_book_model_mismatch",
                                str(apath.relative_to(root)),
                                f"audit {mfield}={av!r} differs from book.json chapter {mfield}={bv!r}",
                            )
                if (
                    translation_map is not None
                    and isinstance(bdata.get("verses"), dict)
                    and (strict or verified)
                ):
                    bverses: dict[int, str] = bdata["verses"]
                    for vnum, btxt in bverses.items():
                        ttxt = translation_map.get(vnum)
                        if isinstance(btxt, str) and isinstance(ttxt, str):
                            if norm_ws(btxt) != norm_ws(ttxt):
                                rep.err(
                                    "state_book_text_mismatch",
                                    f"{tpath.relative_to(root)}#{vnum}",
                                    "final book.json verse text differs from translation state text",
                                )
                                break

    for kind, missing, base in (
        ("translation", missing_trans, ".state/translations"),
        ("audit", missing_audit, ".state/audits"),
    ):
        if missing:
            scope = "required" if strict else "required for verified chapter(s)"
            rep.err(
                f"state_{kind}_missing",
                base,
                f"{len(missing)} {scope} {kind} state file(s) missing; first: "
                + ", ".join(missing[:5])
                + (" ..." if len(missing) > 5 else ""),
            )


# ---------------------------------------------------------------------------
# Book + markdown validation
# ---------------------------------------------------------------------------
def validate_markdown(
    md_path: Path,
    slug: str,
    name: str,
    chapter: int,
    expected_verses: dict[int, str] | None,
    rep: Report,
    strict: bool,
    verified: bool,
) -> None:
    rel = str(md_path.relative_to(md_path.parents[2])) if len(md_path.parents) >= 3 else str(md_path)
    if not md_path.is_file():
        if strict or verified:
            rep.err("chapter_markdown_missing", rel, f"missing markdown for {slug} chapter {chapter}")
        return
    try:
        raw = md_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        rep.err("chapter_markdown_read", rel, f"cannot read UTF-8 markdown: {exc}")
        return
    lines = raw.splitlines()
    if not lines:
        rep.err("chapter_markdown_empty", rel, "markdown file is empty")
        return
    expected_heading = f"# {name} {chapter}"
    if lines[0] != expected_heading:
        rep.err(
            "chapter_markdown_heading",
            rel,
            f"first line {lines[0]!r} != required {expected_heading!r}",
        )
    if len(lines) < 2:
        rep.err("chapter_markdown_blank_line", rel, "missing blank line after heading")
        return
    if lines[1] != "":
        rep.err("chapter_markdown_blank_line", rel, f"second line must be blank, got {lines[1]!r}")
    body = lines[2:]
    expected_count = len(expected_verses) if expected_verses is not None else None
    if expected_count is not None and len(body) != expected_count:
        rep.err(
            "chapter_markdown_count",
            rel,
            f"markdown has {len(body)} verse lines, expected {expected_count}",
        )
    parsed: dict[int, str] = {}
    for idx, line in enumerate(body, start=1):
        m = re.match(r"^\*\*(\d+)\*\* (.+)$", line)
        if not m:
            # Allow detection of extra commentary/sections with clearer message.
            if not re.match(r"^\*\*\d+\*\*", line):
                rep.err(
                    "chapter_markdown_format",
                    f"{rel}:{idx + 2}",
                    f"line is not in '**N** text' format: {line[:60]!r}",
                )
            else:
                rep.err(
                    "chapter_markdown_format",
                    f"{rel}:{idx + 2}",
                    f"line must have exactly one space between '**N**' and verse text: {line[:60]!r}",
                )
            continue
        vnum = int(m.group(1))
        vtext = m.group(2)
        if vnum != idx:
            rep.err(
                "chapter_markdown_verse_sequence",
                f"{rel}:{idx + 2}",
                f"verse marker **{vnum}** at position {idx} (expected **{idx}**)",
            )
        if vnum in parsed:
            rep.err("chapter_markdown_duplicate_verse", f"{rel}:{idx + 2}", f"duplicate verse reference {vnum}")
        parsed[vnum] = vtext
        validate_verse_quality(vtext, f"{rel}:{idx + 2}", rep)
        if expected_verses is not None and vnum in expected_verses:
            book_txt = expected_verses[vnum]
            if isinstance(book_txt, str) and norm_ws(vtext) != norm_ws(book_txt):
                rep.err(
                    "chapter_markdown_text_mismatch",
                    f"{rel}:{idx + 2}",
                    "markdown verse text does not match book.json after whitespace normalization",
                )
    if expected_verses is not None:
        missing = sorted(set(expected_verses) - set(parsed))
        extra = sorted(set(parsed) - set(expected_verses))
        if missing:
            rep.err("chapter_markdown_missing_verses", rel, f"missing verses in markdown: {missing[:10]}")
        if extra:
            rep.err("chapter_markdown_extra_verses", rel, f"unexpected verses in markdown: {extra[:10]}")


def validate_book(
    root: Path,
    canon: tuple[int, str, str, str, int, int],
    rep: Report,
    strict: bool,
    source_index: dict[tuple[str, int], list[int]],
    book_chapter_data: dict[tuple[str, int], dict],
    actual_books: dict[str, dict],
    only_chapter: int | None = None,
) -> None:
    order, slug, name, testament, cch, cverses = canon
    bdir = root / "books" / slug
    bpath = bdir / "book.json"
    rel = f"books/{slug}/book.json"
    actual = {
        "present": False,
        "verified": False,
        "verified_chapters": 0,
        "verified_verses": 0,
        "chapters_present": 0,
        "verses_present": 0,
    }
    actual_books[slug] = actual
    if not bpath.is_file():
        if strict:
            rep.err("book_missing", rel, f"missing book.json for {name}")
        return
    obj = load_json(bpath, rep, "book_json")
    if obj is None:
        actual_books[slug]["present"] = True
        return
    if not isinstance(obj, dict):
        rep.err("book_schema", rel, "root must be a JSON object")
        return
    actual["present"] = True
    rep.stats["books_present"] += 1

    # Schema fields.
    required_top = [
        "schema_version",
        "chapters",
        "book_verified",
        "chapter_count",
        "verse_count",
        "verified_chapters",
        "verified_verses",
        "updated_at",
    ]
    for f in required_top:
        if f not in obj:
            rep.err("book_field_missing", rel, f"missing required field '{f}'")
    schema_version = obj.get("schema_version")
    if schema_version is not None and not (is_nonempty_str(schema_version) or is_int(schema_version)):
        rep.err("book_schema_version", rel, "schema_version must be non-empty string or integer")

    # Book metadata: nested "book" object or top-level fields.
    meta_obj = obj.get("book") if isinstance(obj.get("book"), dict) else obj
    if "book" in obj and obj.get("book") is not None and not isinstance(obj.get("book"), dict):
        rep.err("book_meta_schema", rel, "'book' must be an object if present")
    for mf in ("order", "id", "name", "slug", "testament", "language"):
        if mf not in meta_obj:
            rep.err("book_meta_missing", rel, f"book metadata missing field '{mf}'")
    if meta_obj.get("order") != order:
        rep.err("book_meta_order", rel, f"order {meta_obj.get('order')!r} != canonical {order}")
    if meta_obj.get("name") != name:
        rep.err("book_meta_name", rel, f"name {meta_obj.get('name')!r} != canonical {name!r}")
    if meta_obj.get("slug") != slug:
        rep.err("book_meta_slug", rel, f"slug {meta_obj.get('slug')!r} != canonical {slug!r}")
    test_val = meta_obj.get("testament")
    test_norm = test_val.upper() if isinstance(test_val, str) else None
    testament_ok = test_norm == testament or (
        testament == "OT" and test_norm == "OLD TESTAMENT"
    ) or (testament == "NT" and test_norm == "NEW TESTAMENT")
    if test_val is not None and not testament_ok:
        rep.err("book_meta_testament", rel, f"testament {test_val!r} != canonical {testament!r}")
    if "language" in meta_obj and not is_nonempty_str(meta_obj.get("language")):
        rep.err("book_meta_language", rel, "language must be non-empty string")
    if "language" in meta_obj and isinstance(meta_obj.get("language"), str):
        # The source metadata records the original language ("Hebrew"/"Greek");
        # some producers record the target language ("en"/"English").  Accept
        # any recognized label for either convention, reject unknown values.
        lang = meta_obj["language"].strip().lower()
        if lang not in (
            "en", "eng", "english", "hebrew", "greek", "aramaic", "he", "el", "hbo", "grc"
        ):
            rep.warn("book_meta_language_unusual", rel, f"unrecognized language label {meta_obj['language']!r}")
    if "id" in meta_obj and not (is_nonempty_str(meta_obj.get("id")) or is_int(meta_obj.get("id"))):
        rep.err("book_meta_id", rel, "id must be non-empty string/integer")

    # Book-level counts.
    for f in ("chapter_count", "verse_count", "verified_chapters", "verified_verses"):
        if f in obj and not is_int(obj.get(f)):
            rep.err("book_field_type", rel, f"{f} must be an integer")
    if "chapter_count" in obj and is_int(obj.get("chapter_count")) and obj["chapter_count"] != cch:
        rep.err("book_chapter_count", rel, f"chapter_count {obj['chapter_count']} != canonical {cch}")
    if "verse_count" in obj and is_int(obj.get("verse_count")) and obj["verse_count"] != cverses:
        rep.err("book_verse_count", rel, f"verse_count {obj['verse_count']} != canonical {cverses}")
    if "book_verified" in obj and not isinstance(obj.get("book_verified"), bool):
        rep.err("book_verified_type", rel, "book_verified must be boolean")
    book_verified = obj.get("book_verified") is True
    actual["verified"] = book_verified
    if "updated_at" in obj:
        check_iso_date(obj.get("updated_at"), rep, "book_updated_at", rel, "updated_at")

    chapters = obj.get("chapters")
    if not isinstance(chapters, list):
        rep.err("book_chapters_schema", rel, "chapters must be a list")
        chapters = []

    # Collect duplicate/sequence errors.
    seen_ch: set[int] = set()
    verified_chapters_actual = 0
    verified_verses_actual = 0
    chapters_present = 0
    verses_present = 0
    chapter_numbers: list[int] = []
    book_text_seen: dict[str, tuple[int, int]] = {}

    for pos, che in enumerate(chapters, start=1):
        if not isinstance(che, dict):
            rep.err("chapter_schema", f"{rel}#chapters[{pos - 1}]", "chapter entry must be an object")
            continue
        ch_num = che.get("chapter")
        if isinstance(ch_num, str) and ch_num.isdigit():
            ch_num = int(ch_num)
        if not is_int(ch_num):
            rep.err("chapter_number", f"{rel}#chapters[{pos - 1}]", f"invalid/missing chapter number {che.get('chapter')!r}")
            continue
        ch = ch_num
        if only_chapter is not None and ch != only_chapter:
            continue
        cpath = f"books/{slug}/{ch}.md"
        erel = f"books/{slug}/book.json#{ch}"
        if ch in seen_ch:
            rep.err("chapter_duplicate", erel, f"duplicate chapter entry {ch}")
            continue
        seen_ch.add(ch)
        chapter_numbers.append(ch)
        if ch < 1 or ch > cch:
            rep.err("chapter_out_of_range", erel, f"chapter {ch} outside canonical 1..{cch}")
        if strict:
            # Strict final requires all canonical chapters 1..cch in order.
            if only_chapter is None and ch != pos:
                rep.err("chapter_sequence", erel, f"chapter at position {pos} is numbered {ch} (must be contiguous 1..n)")
        else:
            # In allow-incomplete mode pipeline may have a partial, sorted list
            # of verified chapters (e.g. [2, 5]); out-of-order entries are bad.
            if len(chapter_numbers) >= 2 and ch < chapter_numbers[-2]:
                rep.err("chapter_order", erel, "chapter entries are not in ascending order")

        required_ch_fields = [
            "chapter",
            "verse_count",
            "verified",
            "translator_model",
            "auditor_model",
            "verified_at",
            "markdown",
            "verses",
        ]
        for f in required_ch_fields:
            if f not in che:
                rep.err("chapter_field_missing", erel, f"missing required chapter field '{f}'")
        if "verse_count" in che and not is_int(che.get("verse_count")):
            rep.err("chapter_verse_count_type", erel, "verse_count must be integer")
        if "verified" in che and not isinstance(che.get("verified"), bool):
            rep.err("chapter_verified_type", erel, "verified must be boolean")
        verified = che.get("verified") is True
        if "markdown" in che and not is_nonempty_str(che.get("markdown")):
            rep.err("chapter_markdown_field", erel, "markdown field must be non-empty string")
        if verified:
            verified_chapters_actual += 1
            for mf in ("translator_model", "auditor_model"):
                if not is_nonempty_str(che.get(mf)):
                    rep.err("chapter_model_missing", erel, f"verified chapter requires non-empty {mf}")
                else:
                    allowed_models = ALLOWED_TRANSLATORS if mf == "translator_model" else ALLOWED_AUDITORS
                    if che[mf] not in allowed_models:
                        rep.err(
                            "chapter_model_value",
                            erel,
                            f"{mf}={che[mf]!r} is not one of {sorted(allowed_models)!r}",
                        )
            if is_nonempty_str(che.get("translator_model")) and che.get("translator_model") == che.get("auditor_model"):
                rep.err("chapter_models_same", erel, "translator_model and auditor_model must differ")
            if "verified_at" in che:
                check_iso_date(che.get("verified_at"), rep, "chapter_verified_at", erel, "verified_at")
            elif "verified_at" not in che:
                pass  # missing field already reported
        else:
            # Unverified entries may be null/empty, but if non-empty must be typed.
            for mf in ("translator_model", "auditor_model", "verified_at"):
                if mf in che and che.get(mf) is not None and not isinstance(che.get(mf), str):
                    rep.err("chapter_field_type", erel, f"{mf} must be string or null")
            if is_nonempty_str(che.get("verified_at")):
                check_iso_date(che.get("verified_at"), rep, "chapter_verified_at", erel, "verified_at")

        verses = che.get("verses")
        if not isinstance(verses, list):
            rep.err("chapter_verses_schema", erel, "verses must be a list")
            verses = []
        ch_verse_map: dict[int, str] = {}
        ch_seen: set[int] = set()
        ch_verse_dups: dict[str, int] = {}
        for vpos, ve in enumerate(verses, start=1):
            vrel = f"{erel}:v{vpos}"
            if not isinstance(ve, dict):
                rep.err("verse_schema", vrel, "verse entry must be an object {verse,text}")
                continue
            vnum = ve.get("verse")
            if isinstance(vnum, str) and vnum.isdigit():
                vnum = int(vnum)
            if not is_int(vnum):
                rep.err("verse_number", vrel, f"missing/invalid verse number {ve.get('verse')!r}")
                continue
            if vnum in ch_seen:
                rep.err("verse_duplicate_ref", f"{erel}:{vnum}", f"duplicate verse reference {vnum}")
                continue
            ch_seen.add(vnum)
            if vnum != vpos:
                rep.err("verse_sequence", f"{erel}:{vnum}", f"verse at position {vpos} numbered {vnum} (must be contiguous 1..n)")
            if "text" not in ve:
                rep.err("verse_text_missing", f"{erel}:{vnum}", "missing verse text field")
                continue
            vtext = ve.get("text")
            validate_verse_quality(vtext, f"{erel}:{vnum}", rep)
            if isinstance(vtext, str):
                ch_verse_map[vnum] = vtext
                nv = norm_ws(vtext)
                if len(vtext) > 60:
                    if nv in ch_verse_dups:
                        if len(vtext) > 120:
                            rep.err(
                                "verse_duplicate_long_text",
                                f"{erel}:{vnum}",
                                f"exact duplicate text (>120 chars) of verse {ch_verse_dups[nv]} in same chapter",
                            )
                        else:
                            rep.warn(
                                "verse_duplicate_text_warning",
                                f"{erel}:{vnum}",
                                f"same text (>60 chars) as verse {ch_verse_dups[nv]} in same chapter",
                            )
                    else:
                        ch_verse_dups[nv] = vnum
                    if nv in book_text_seen and book_text_seen[nv][0] != ch:
                        prev_ch, prev_v = book_text_seen[nv]
                        rep.warn(
                            "verse_duplicate_book_warning",
                            f"{erel}:{vnum}",
                            f"same text (>60 chars) as {slug} {prev_ch}:{prev_v}",
                        )
                    else:
                        book_text_seen[nv] = (ch, vnum)

        if "verse_count" in che and is_int(che.get("verse_count")):
            if che["verse_count"] != len(verses):
                rep.err(
                    "chapter_verse_count_mismatch",
                    erel,
                    f"verse_count {che['verse_count']} != actual verses {len(verses)}",
                )
        # Canonical per-chapter count via validated source text, when available.
        canon_ch_verses: list[int] | None = None
        if (slug, ch) in source_index:
            canon_ch_verses = source_index[(slug, ch)]
            if len(verses) != len(canon_ch_verses):
                rep.err(
                    "chapter_canonical_verse_count",
                    erel,
                    f"chapter has {len(verses)} verses, canonical source has {len(canon_ch_verses)}",
                )
        if verified:
            verified_verses_actual += len(verses)
        chapters_present += 1
        verses_present += len(verses)
        book_chapter_data[(slug, ch)] = {
            "verified": verified,
            "translator_model": che.get("translator_model"),
            "auditor_model": che.get("auditor_model"),
            "verses": ch_verse_map,
            "chapter": che,
        }

        # Markdown validation for every listed chapter.
        validate_markdown(
            root / "books" / slug / f"{ch}.md",
            slug,
            name,
            ch,
            ch_verse_map if "verses" in che and isinstance(verses, list) else None,
            rep,
            strict,
            verified,
        )

    if only_chapter is not None:
        if only_chapter not in seen_ch:
            rep.err("chapter_missing", rel, f"selected chapter {only_chapter} is missing from book.json")
            md = bdir / f"{only_chapter}.md"
            # Still check any markdown that Writer saved.
            if md.is_file():
                validate_markdown(md, slug, name, only_chapter, None, rep, True, False)
        actual["verified_chapters"] = verified_chapters_actual
        actual["verified_verses"] = verified_verses_actual
        actual["chapters_present"] = chapters_present
        actual["verses_present"] = verses_present
        rep.stats["chapters_present"] += chapters_present
        rep.stats["verses_present"] += verses_present
        rep.stats["chapters_verified"] += verified_chapters_actual
        rep.stats["verses_verified"] += verified_verses_actual
        return

    # Book-level structural expectations.
    if len(chapters) != cch:
        if strict:
            rep.err("book_chapters_len", rel, f"chapters array has {len(chapters)} entries, expected {cch}")
        else:
            # Missing tail chapters are pending in allow-incomplete; gaps/unexpected
            # entries are caught above.
            pass
    if strict or book_verified:
        missing_ch = [c for c in range(1, cch + 1) if c not in seen_ch]
        if missing_ch:
            rep.err(
                "book_chapters_missing",
                rel,
                f"missing {len(missing_ch)} chapters: {missing_ch[:10]}{' ...' if len(missing_ch) > 10 else ''}",
            )
    if len(chapters) == cch:
        sum_verses = sum(is_int(che.get("verse_count")) and che.get("verse_count") or (len(che.get("verses", [])) if isinstance(che.get("verses"), list) else 0) for che in chapters if isinstance(che, dict))
        if sum_verses != cverses and is_int(obj.get("verse_count")) and obj.get("verse_count") == cverses:
            rep.err(
                "book_verse_sum",
                rel,
                f"sum of chapter verses {sum_verses} != canonical {cverses}",
            )

    if is_int(obj.get("verified_chapters")) and obj["verified_chapters"] != verified_chapters_actual:
        rep.err(
            "book_verified_chapters_count",
            rel,
            f"verified_chapters {obj['verified_chapters']} != actual verified chapters {verified_chapters_actual}",
        )
    if is_int(obj.get("verified_verses")) and obj["verified_verses"] != verified_verses_actual:
        rep.err(
            "book_verified_verses_count",
            rel,
            f"verified_verses {obj['verified_verses']} != actual verified verses {verified_verses_actual}",
        )
    if book_verified:
        if verified_chapters_actual != cch:
            rep.err("book_verified_incomplete", rel, f"book_verified true but only {verified_chapters_actual}/{cch} chapters verified")
        if verified_verses_actual != cverses:
            rep.err("book_verified_incomplete", rel, f"book_verified true but only {verified_verses_actual}/{cverses} verses verified")
    elif strict:
        rep.err("book_not_verified", rel, "strict mode requires book_verified=true")

    # Unexpected markdown files in the book directory.
    if bdir.is_dir():
        for md in sorted(bdir.glob("*.md")):
            if md.stem.isdigit():
                num = int(md.stem)
                if num not in seen_ch and (strict or 1 <= num <= cch):
                    if strict:
                        rep.err(
                            "unexpected_chapter_markdown",
                            f"books/{slug}/{md.name}",
                            "markdown chapter not present in book.json",
                        )
                    else:
                        rep.warn(
                            "pending_chapter_markdown",
                            f"books/{slug}/{md.name}",
                            "markdown chapter present but not yet listed in book.json",
                        )

    actual["verified_chapters"] = verified_chapters_actual
    actual["verified_verses"] = verified_verses_actual
    actual["chapters_present"] = chapters_present
    actual["verses_present"] = verses_present
    rep.stats["chapters_present"] += chapters_present
    rep.stats["verses_present"] += verses_present
    rep.stats["chapters_verified"] += verified_chapters_actual
    rep.stats["verses_verified"] += verified_verses_actual
    if book_verified:
        rep.stats["books_verified"] += 1


# ---------------------------------------------------------------------------
# progress.json
# ---------------------------------------------------------------------------
def validate_progress(
    root: Path,
    rep: Report,
    strict: bool,
    actual_books: dict[str, dict],
    actual_totals: dict[str, int],
) -> None:
    p = root / "progress.json"
    if not p.is_file():
        if strict:
            rep.err("progress_missing", "progress.json", "required progress.json is missing")
        return
    obj = load_json(p, rep, "progress_json")
    if obj is None:
        return
    if not isinstance(obj, dict):
        rep.err("progress_schema", "progress.json", "root must be a JSON object")
        return

    def missing_field(field: str, code: str = "progress_field_missing") -> None:
        if strict:
            rep.err(code, "progress.json", f"missing required field '{field}'")

    for field in ("schema_version", "task", "status", "totals", "models", "book_progress"):
        if field not in obj:
            missing_field(field)

    if "schema_version" in obj and not (is_nonempty_str(obj.get("schema_version")) or is_int(obj.get("schema_version"))):
        rep.err("progress_schema_version", "progress.json", "schema_version must be non-empty string or integer")
    if "task" in obj and obj.get("task") != "T-189":
        rep.err("progress_task", "progress.json", f"task {obj.get('task')!r} != 'T-189'")
    if "status" in obj and not is_nonempty_str(obj.get("status")):
        rep.err("progress_status_type", "progress.json", "status must be non-empty string")

    totals = obj.get("totals")
    if "totals" in obj:
        if not isinstance(totals, dict):
            rep.err("progress_totals_type", "progress.json", "totals must be an object")
        else:
            required_totals = {
                "books": EXPECTED_BOOKS,
                "books_verified": None,
                "chapters": EXPECTED_CHAPTERS,
                "chapters_verified": None,
                "verses": EXPECTED_VERSES,
                "verses_verified": None,
            }
            for k, fixed in required_totals.items():
                if k not in totals:
                    if strict:
                        rep.err("progress_totals_field", "progress.json", f"totals missing '{k}'")
                    continue
                val = totals[k]
                if not is_int(val):
                    rep.err("progress_totals_type", "progress.json", f"totals.{k} must be integer")
                    continue
                if fixed is not None and val != fixed:
                    rep.err("progress_totals_value", "progress.json", f"totals.{k}={val} != {fixed}")
                if fixed is None:
                    expected_actual = actual_totals.get(k)
                    if expected_actual is not None and val != expected_actual:
                        rep.err(
                            "progress_totals_inconsistent",
                            "progress.json",
                            f"totals.{k}={val} != actual {expected_actual}",
                        )
                    maxval = EXPECTED_BOOKS if k == "books_verified" else EXPECTED_CHAPTERS if k == "chapters_verified" else EXPECTED_VERSES
                    if not (0 <= val <= maxval):
                        rep.err("progress_totals_range", "progress.json", f"totals.{k}={val} out of range 0..{maxval}")

    models = obj.get("models")
    if "models" in obj:
        if not isinstance(models, (dict, list)) or not models:
            rep.err("progress_models_type", "progress.json", "models must be a non-empty object or list")
        elif isinstance(models, dict):
            for k, v in models.items():
                if not isinstance(v, (str, dict, list)) or (isinstance(v, str) and not v.strip()):
                    rep.err("progress_models_value", "progress.json", f"models.{k} has invalid value")
            if strict:
                for key, expected in (
                    ("translator", EXPECTED_TRANSLATOR),
                    ("translator_model", EXPECTED_TRANSLATOR),
                    ("auditor", EXPECTED_AUDITOR),
                    ("auditor_model", EXPECTED_AUDITOR),
                ):
                    allowed_models = ALLOWED_TRANSLATORS if key.startswith("translator") else ALLOWED_AUDITORS
                    if key in models and (
                        not isinstance(models[key], str) or models[key] not in allowed_models
                    ):
                        rep.err(
                            "progress_models_final",
                            "progress.json",
                            f"models.{key}={models[key]!r} is not one of {sorted(allowed_models)!r}",
                        )

    bp = obj.get("book_progress")
    if "book_progress" in obj:
        if not isinstance(bp, list):
            rep.err("progress_book_progress_type", "progress.json", "book_progress must be a list")
        else:
            seen_bp: set[str] = set()
            order_seen: list[int] = []
            for i, item in enumerate(bp):
                ipath = f"progress.json#book_progress[{i}]"
                if isinstance(item, str):
                    slug = item if item in BOOK_BY_SLUG else None
                elif isinstance(item, dict):
                    slug = None
                    for f in ("slug", "book", "id", "book_slug"):
                        v = item.get(f)
                        if isinstance(v, str):
                            lv = v.strip().lower()
                            if lv in BOOK_BY_SLUG:
                                slug = lv
                                break
                            if lv in BOOK_BY_NAME:
                                slug = BOOK_BY_NAME[lv][1]
                                break
                    if slug is None and is_int(item.get("order")) and item.get("order") in BOOK_BY_ORDER:
                        slug = BOOK_BY_ORDER[item["order"]][1]
                else:
                    rep.err("progress_book_item_schema", ipath, "book_progress item must be object or slug string")
                    continue
                if slug is None:
                    rep.err("progress_book_item_slug", ipath, f"unrecognized book entry: {item!r}")
                    continue
                if slug in seen_bp:
                    rep.err("progress_book_item_duplicate", ipath, f"duplicate book progress entry {slug}")
                    continue
                seen_bp.add(slug)
                canon = BOOK_BY_SLUG[slug]
                actual = actual_books.get(slug, {})
                if isinstance(item, dict):
                    if "order" in item:
                        order_seen.append(item["order"] if is_int(item["order"]) else -1)
                        if item["order"] != canon[0]:
                            rep.err("progress_book_item_order", ipath, f"order {item['order']!r} != canonical {canon[0]}")
                    for f, fixed in (
                        ("chapters_total", canon[4]),
                        ("verses_total", canon[5]),
                    ):
                        if f in item:
                            if not is_int(item[f]):
                                rep.err("progress_book_item_type", ipath, f"{slug} {f} must be integer")
                            elif item[f] != fixed:
                                rep.err(
                                    "progress_book_item_total",
                                    ipath,
                                    f"{slug} {f}={item[f]} != canonical {fixed}",
                                )
                    if "slug" in item and item["slug"] != slug:
                        # If slug came from order/id then be tolerant? Requirement slugs exact.
                        rep.err("progress_book_item_slug_value", ipath, f"slug {item['slug']!r} != {slug!r}")
                    # Compare any explicit verified counters / status fields with actual.
                    for f, actual_key in (
                        ("chapters_verified", "verified_chapters"),
                        ("verses_verified", "verified_verses"),
                    ):
                        if f in item and is_int(item[f]):
                            if item[f] != actual.get(actual_key, 0):
                                rep.err(
                                    "progress_book_item_count",
                                    ipath,
                                    f"{slug} {f}={item[f]} != actual {actual.get(actual_key, 0)}",
                                )
                    item_verified = item.get("verified") if isinstance(item.get("verified"), bool) else None
                    if item_verified is None:
                        for f in ("book_verified", "is_verified"):
                            if isinstance(item.get(f), bool):
                                item_verified = item[f]
                                break
                    if item_verified is True and not actual.get("verified", False):
                        rep.err(
                            "progress_book_item_verified",
                            ipath,
                            f"{slug} marked verified in progress but not verified in book.json",
                        )
                    if item_verified is False and actual.get("verified", False):
                        rep.err(
                            "progress_book_item_verified",
                            ipath,
                            f"{slug} marked unverified in progress but verified in book.json",
                        )
                    status = item.get("status")
                    if isinstance(status, str) and actual.get("verified", False):
                        if status.lower() in ("pending", "not_started", "unverified", "missing"):
                            rep.err(
                                "progress_book_item_status",
                                ipath,
                                f"{slug} is verified in book.json but status={status!r} in progress",
                            )
                    elif isinstance(status, str) and status.lower() in ("verified", "complete", "completed", "done", "passed"):
                        if not actual.get("verified", False):
                            rep.err(
                                "progress_book_item_status",
                                ipath,
                                f"{slug} status={status!r} in progress but book.json is missing/not verified",
                            )
            if strict:
                missing = [b[1] for b in CANONICAL_BOOKS if b[1] not in seen_bp]
                if missing:
                    rep.err(
                        "progress_books_missing",
                        "progress.json",
                        f"book_progress missing {len(missing)} books: {missing[:8]}{' ...' if len(missing) > 8 else ''}",
                    )
                if order_seen and order_seen != sorted(order_seen):
                    rep.err("progress_books_order", "progress.json", "book_progress order is not canonical")

    if strict:
        if obj.get("status") != "complete":
            rep.err("progress_status", "progress.json", f"status {obj.get('status')!r} != 'complete'")
        if isinstance(totals, dict):
            expected_full = {
                "books": EXPECTED_BOOKS,
                "books_verified": EXPECTED_BOOKS,
                "chapters": EXPECTED_CHAPTERS,
                "chapters_verified": EXPECTED_CHAPTERS,
                "verses": EXPECTED_VERSES,
                "verses_verified": EXPECTED_VERSES,
            }
            for k, wanted in expected_full.items():
                if totals.get(k) != wanted:
                    rep.err("progress_final_totals", "progress.json", f"strict final totals.{k}={totals.get(k)!r} != {wanted}")
    else:
        # If progress claims completion, require final counts consistent.
        if obj.get("status") == "complete":
            if isinstance(totals, dict):
                for k, wanted in (
                    ("books_verified", EXPECTED_BOOKS),
                    ("chapters_verified", EXPECTED_CHAPTERS),
                    ("verses_verified", EXPECTED_VERSES),
                ):
                    if totals.get(k) != wanted:
                        rep.err(
                            "progress_status_inconsistent",
                            "progress.json",
                            f"status is 'complete' but totals.{k}={totals.get(k)!r} != {wanted}",
                        )


# ---------------------------------------------------------------------------
# Main orchestration
# ---------------------------------------------------------------------------
def run_chapter_validation(root: Path, book: str, chapter: int) -> tuple[Report, dict]:
    """Validate one chapter. Writer runs this before Editor audits the chapter."""
    rep = Report()
    canon = BOOK_BY_SLUG[book]
    key = (book, chapter)

    # Read the source index without rejecting this chapter for unrelated source entries.
    source_rep = Report()
    source_index = validate_source_text(root / "sources" / "source_text.json", root, source_rep, False)
    if key not in source_index:
        rep.err("source_chapter_missing", "sources/source_text.json", f"no source verses for {book} chapter {chapter}")
        rep.errors.extend(source_rep.errors)

    actual_books: dict[str, dict] = {}
    book_chapter_data: dict[tuple[str, int], dict] = {}
    bpath = root / "books" / book / "book.json"
    validate_book(root, canon, rep, True, source_index, book_chapter_data, actual_books, only_chapter=chapter)

    # Use non-strict state mode so an unverified chapter may wait for its first audit.
    validate_state(root, rep, False, source_index, book_chapter_data, actual_books, only=key)

    tpath = root / ".state" / "translations" / book / f"{chapter}.json"
    apath = root / ".state" / "audits" / book / f"{chapter}.json"
    bdata = book_chapter_data.get(key)

    if not tpath.is_file():
        if not any(e.startswith("[state_translation_missing]") for e in rep.errors):
            rep.err("state_translation_missing", str(tpath.relative_to(root)),
                    "selected chapter translation state is missing")
    if bdata is None and not (root / "books" / book / f"{chapter}.md").is_file():
        rep.err("chapter_markdown_missing", f"books/{book}/{chapter}.md",
                f"missing markdown for {book} chapter {chapter}")

    if tpath.is_file():
        tobj = load_json(tpath, Report(), "state_translation_json")
        if isinstance(tobj, dict):
            for field in ("translator_model",):
                val = tobj.get(field)
                if val is not None and (not isinstance(val, str) or val not in ALLOWED_TRANSLATORS):
                    rep.err("state_translation_translator_model", str(tpath.relative_to(root)),
                            f"{field} {val!r} is not one of {sorted(ALLOWED_TRANSLATORS)!r}")
            tmap = parse_translation_mapping(tobj.get("translation"))
            if tmap is not None and bdata is not None and isinstance(bdata.get("verses"), dict):
                bverses = bdata["verses"]
                if set(bverses) != set(tmap):
                    rep.err("state_book_verse_mismatch", str(bpath.relative_to(root)),
                            f"chapter {chapter} verse set differs between book.json and translation state")
                for vnum, btxt in bverses.items():
                    ttxt = tmap.get(vnum)
                    msg = f"[state_book_text_mismatch] {tpath.relative_to(root)}#{vnum}: final book.json verse text differs from translation state text"
                    if isinstance(btxt, str) and isinstance(ttxt, str) and norm_ws(btxt) != norm_ws(ttxt):
                        if msg not in rep.errors:
                            rep.errors.append(msg)
                            break

    if bdata is not None and not bdata.get("verified"):
        entry = bdata.get("chapter", {})
        tm = entry.get("translator_model")
        am = entry.get("auditor_model")
        if is_nonempty_str(tm) and tm not in ALLOWED_TRANSLATORS:
            rep.err("chapter_model_value", f"books/{book}/book.json#{chapter}",
                    f"translator_model={tm!r} is not one of {sorted(ALLOWED_TRANSLATORS)!r}")
        if is_nonempty_str(am) and am not in ALLOWED_AUDITORS:
            rep.err("chapter_model_value", f"books/{book}/book.json#{chapter}",
                    f"auditor_model={am!r} is not one of {sorted(ALLOWED_AUDITORS)!r}")
        if not apath.is_file():
            rep.warn("state_audit_pending", str(apath.relative_to(root)),
                     "no audit yet; chapter is ready to hand to Editor if there are no errors")

    stats = rep.stats
    summary = {
        "strict": False,
        "allow_incomplete": True,
        "book": book,
        "chapter": chapter,
        "error_count": len(rep.errors),
        "warning_count": len(rep.warnings),
        "chapters_total": 1,
        "chapters_present": stats["chapters_present"],
        "chapters_verified": stats["chapters_verified"],
        "verses_total": len(source_index.get(key, [])),
        "verses_present": stats["verses_present"],
        "verses_verified": stats["verses_verified"],
        "errors_truncated": len(rep.errors) > 100,
        "warnings_truncated": len(rep.warnings) > 100,
    }
    return rep, {
        "ok": len(rep.errors) == 0,
        "strict": False,
        "errors": rep.errors[:100],
        "warnings": rep.warnings[:100],
        "summary": summary,
    }


def run_validation(root: Path, allow_incomplete: bool) -> tuple[Report, dict]:
    strict = not allow_incomplete
    rep = Report()

    # Sources first so canonical per-chapter verse counts are available.
    source_index = validate_source_text(root / "sources" / "source_text.json", root, rep, strict)
    validate_sources(root, rep, strict, source_index)
    validate_root_docs(root, rep, strict)

    actual_books: dict[str, dict] = {}
    book_chapter_data: dict[tuple[str, int], dict] = {}

    books_dir = root / "books"
    if books_dir.is_dir():
        for entry in sorted(books_dir.iterdir()):
            if entry.is_dir() and entry.name not in BOOK_BY_SLUG:
                rep.err(
                    "book_unknown_dir",
                    str(entry.relative_to(root)),
                    f"unknown book directory slug {entry.name!r}",
                )
    elif strict:
        rep.err("books_dir_missing", "books", "required books/ directory is missing")

    for canon in CANONICAL_BOOKS:
        validate_book(root, canon, rep, strict, source_index, book_chapter_data, actual_books)

    # State validation against present book chapter metadata/source counts.
    validate_state(root, rep, strict, source_index, book_chapter_data, actual_books)

    # Progress validation against actual validated books.
    actual_totals = {
        "books_verified": sum(1 for b in actual_books.values() if b.get("verified")),
        "chapters_verified": sum(int(b.get("verified_chapters", 0)) for b in actual_books.values()),
        "verses_verified": sum(int(b.get("verified_verses", 0)) for b in actual_books.values()),
    }
    validate_progress(root, rep, strict, actual_books, actual_totals)

    # Summary.
    stats = rep.stats
    summary = {
        "strict": strict,
        "allow_incomplete": allow_incomplete,
        "error_count": len(rep.errors),
        "warning_count": len(rep.warnings),
        "books_total": EXPECTED_BOOKS,
        "books_present": stats["books_present"],
        "books_verified": stats["books_verified"],
        "chapters_total": EXPECTED_CHAPTERS,
        "chapters_present": stats["chapters_present"],
        "chapters_verified": stats["chapters_verified"],
        "verses_total": EXPECTED_VERSES,
        "verses_present": stats["verses_present"],
        "verses_verified": stats["verses_verified"],
        "pending_books": max(0, EXPECTED_BOOKS - stats["books_present"]),
        "pending_chapters": max(0, EXPECTED_CHAPTERS - stats["chapters_present"]),
        "pending_verses": max(0, EXPECTED_VERSES - stats["verses_present"]),
        "unverified_books": max(0, stats["books_present"] - stats["books_verified"]),
        "unverified_chapters": max(0, stats["chapters_present"] - stats["chapters_verified"]),
        "unverified_verses": max(0, stats["verses_present"] - stats["verses_verified"]),
        "errors_truncated": len(rep.errors) > 100,
        "warnings_truncated": len(rep.warnings) > 100,
    }
    result = {
        "ok": len(rep.errors) == 0,
        "strict": strict,
        "errors": rep.errors[:100],
        "warnings": rep.warnings[:100],
        "summary": summary,
    }
    return rep, result


def main(argv: list[str] | None = None) -> int:
    default_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(
        description="Validate T-189 Bible translation deliverables (structural + integrity checks).",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=default_root,
        help="repository root (default: parent directory of scripts/)",
    )
    parser.add_argument(
        "--allow-incomplete",
        action="store_true",
        help="check existing artifacts only; report missing/pending items without failing on them",
    )
    parser.add_argument("--book", help="check only this book (for example 01-genesis); use with --chapter")
    parser.add_argument("--chapter", type=int, help="check only this chapter number; use with --book")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON result")
    parser.add_argument("--quiet", action="store_true", help="suppress summary/warnings; print only errors")
    args = parser.parse_args(argv)

    if (args.book is None) != (args.chapter is None):
        parser.error("--book and --chapter must be used together")
    if args.book is not None:
        if args.book not in BOOK_BY_SLUG:
            parser.error(f"unknown book {args.book!r}; use a slug such as 01-genesis")
        max_ch = BOOK_BY_SLUG[args.book][4]
        if not 1 <= args.chapter <= max_ch:
            parser.error(f"chapter must be between 1 and {max_ch} for {args.book}")

    root = args.root.resolve()
    if not root.is_dir():
        result = {
            "ok": False,
            "strict": not args.allow_incomplete,
            "errors": [f"[root_missing] {root}: root directory does not exist"],
            "warnings": [],
            "summary": {"error_count": 1, "warning_count": 0},
        }
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(result["errors"][0], file=sys.stderr)
        return 1

    if args.book is not None:
        rep, result = run_chapter_validation(root, args.book, args.chapter)
    else:
        rep, result = run_validation(root, args.allow_incomplete)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        mode = "STRICT FINAL" if result["strict"] else "ALLOW-INCOMPLETE"
        if not args.quiet and args.book is not None:
            s = result["summary"]
            print(f"T-189 chapter validation {args.book} {args.chapter}: {'PASS' if result['ok'] else 'FAIL'}")
            print(
                "Chapters: {chapters_verified}/{chapters_total} verified ({chapters_present} present)".format(**s)
            )
            print(
                "Verses:   {verses_verified}/{verses_total} verified ({verses_present} present)".format(**s)
            )
            print(f"Errors: {s['error_count']} | Warnings: {s['warning_count']}")
        elif not args.quiet:
            s = result["summary"]
            print(f"T-189 validation ({mode}): {'PASS' if result['ok'] else 'FAIL'}")
            print(
                "Books:    {books_verified}/{books_total} verified "
                "({books_present} present, {pending_books} pending)".format(**s)
            )
            print(
                "Chapters: {chapters_verified}/{chapters_total} verified "
                "({chapters_present} present, {pending_chapters} pending)".format(**s)
            )
            print(
                "Verses:   {verses_verified}/{verses_total} verified "
                "({verses_present} present, {pending_verses} pending)".format(**s)
            )
            print(
                f"Errors: {s['error_count']}"
                + (f" (showing first {len(result['errors'])})" if s.get("errors_truncated") else "")
                + f" | Warnings: {s['warning_count']}"
                + (f" (showing first {len(result['warnings'])})" if s.get("warnings_truncated") else "")
            )
        if result["errors"]:
            for line in result["errors"]:
                print(f"ERROR {line}", file=sys.stderr if args.quiet else sys.stdout)
            if result["summary"].get("errors_truncated"):
                print(
                    f"... {result['summary']['error_count'] - len(result['errors'])} more errors omitted",
                    file=sys.stderr if args.quiet else sys.stdout,
                )
        if not args.quiet and result["warnings"]:
            for line in result["warnings"]:
                print(f"WARN  {line}")
            if result["summary"].get("warnings_truncated"):
                print(f"... {result['summary']['warning_count'] - len(result['warnings'])} more warnings omitted")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
