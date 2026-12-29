#!/usr/bin/env python3
"""Read-only lookup of the Swete Septuagint for Open Scripture English.

Input references use this project's Old Testament book slugs (NN-slug) and
KJV/Protestant versification. The helper maps them to the numbering used in the
locally stored Swete digitization and prints the Greek text found there.

The helper never writes files and contains no Septuagint text. It reads only
from the local data directory (default /workspace/reference/lxx-swete/data,
override with --data-dir or the LXX_SWETE_DIR environment variable).

Usage:
  lxx_lookup.py BOOK CHAPTER [VERSE]
  lxx_lookup.py --list-books
  lxx_lookup.py --self-test

BOOK may be a slug such as 19-psalms, the slug without its number (psalms),
or the English book name (Psalms, 1 Samuel).

Exit codes: 0 ok; 1 self-test failure; 2 bad request; 3 not mapped reliably
or not present in the local data; 4 local data missing.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from collections import OrderedDict

DEFAULT_DATA_DIR = "/workspace/reference/lxx-swete/data"

# slug -> (English name, Swete file, Swete book label)
BOOKS = OrderedDict([
    ("01-genesis", ("Genesis", "01.Genesis.txt", "Genesis")),
    ("02-exodus", ("Exodus", "02.Exodus.txt", "Exodus")),
    ("03-leviticus", ("Leviticus", "03.Leviticus.txt", "Leviticus")),
    ("04-numbers", ("Numbers", "04.Numeri.txt", "Numbers (Numeri)")),
    ("05-deuteronomy", ("Deuteronomy", "05.Deuteronomium.txt", "Deuteronomy")),
    ("06-joshua", ("Joshua", "06.Josue.txt", "Joshua (Josue)")),
    ("07-judges", ("Judges", "08.Judices.txt", "Judges (Judices)")),
    ("08-ruth", ("Ruth", "10.Ruth.txt", "Ruth")),
    ("09-1-samuel", ("1 Samuel", "11.Regnorum_I.txt", "1 Kingdoms (Regnorum I)")),
    ("10-2-samuel", ("2 Samuel", "12.Regnorum_II.txt", "2 Kingdoms (Regnorum II)")),
    ("11-1-kings", ("1 Kings", "13.Regnorum_III.txt", "3 Kingdoms (Regnorum III)")),
    ("12-2-kings", ("2 Kings", "14.Regnorum_IV.txt", "4 Kingdoms (Regnorum IV)")),
    ("13-1-chronicles", ("1 Chronicles", "15.Paralipomenon_I.txt", "1 Paralipomenon")),
    ("14-2-chronicles", ("2 Chronicles", "16.Paralipomenon_II.txt", "2 Paralipomenon")),
    ("15-ezra", ("Ezra", "18.Esdras_B.txt", "Esdras B (Ezra part)")),
    ("16-nehemiah", ("Nehemiah", "18.Esdras_B.txt", "Esdras B (Nehemiah part)")),
    ("17-esther", ("Esther", "19.Esther.txt", "Esther")),
    ("18-job", ("Job", "32.Job.txt", "Job")),
    ("19-psalms", ("Psalms", "27.Psalmi.txt", "Psalms")),
    ("20-proverbs", ("Proverbs", "29.Proverbia.txt", "Proverbs")),
    ("21-ecclesiastes", ("Ecclesiastes", None, None)),
    ("22-song-of-solomon", ("Song of Solomon", "31.Canticum.txt", "Song of Songs (Canticum)")),
    ("23-isaiah", ("Isaiah", "48.Isaias.txt", "Isaiah")),
    ("24-jeremiah", ("Jeremiah", "49.Jeremias.txt", "Jeremiah")),
    ("25-lamentations", ("Lamentations", "51.Threni_seu_Lamentationes.txt", "Lamentations (Threni)")),
    ("26-ezekiel", ("Ezekiel", "53.Ezechiel.txt", "Ezekiel")),
    ("27-daniel", ("Daniel", "57.Daniel_Theodotionis_versio.txt", "Daniel (Theodotion)")),
    ("28-hosea", ("Hosea", "36.Osee.txt", "Hosea (Osee)")),
    ("29-joel", ("Joel", "39.Joel.txt", "Joel")),
    ("30-amos", ("Amos", "37.Amos.txt", "Amos")),
    ("31-obadiah", ("Obadiah", "40.Abdias.txt", "Obadiah (Abdias)")),
    ("32-jonah", ("Jonah", "41.Jonas.txt", "Jonah")),
    ("33-micah", ("Micah", "38.Michaeas.txt", "Micah (Michaeas)")),
    ("34-nahum", ("Nahum", "42.Nahum.txt", "Nahum")),
    ("35-habakkuk", ("Habakkuk", "43.Habacuc.txt", "Habakkuk (Habacuc)")),
    ("36-zephaniah", ("Zephaniah", "44.Sophonias.txt", "Zephaniah (Sophonias)")),
    ("37-haggai", ("Haggai", "45.Aggaeus.txt", "Haggai (Aggaeus)")),
    ("38-zechariah", ("Zechariah", "46.Zacharias.txt", "Zechariah (Zacharias)")),
    ("39-malachi", ("Malachi", "47.Malachias.txt", "Malachi (Malachias)")),
])

UNAVAILABLE = {
    "21-ecclesiastes": (
        "Ecclesiastes is not present in the local Swete digitization "
        "(nathans/lxx-swete has no Ecclesiastes file), so it cannot be looked up."
    ),
}

# Chapters whose Swete verse numbering follows the Hebrew chapter divisions
# rather than KJV, so a KJV verse number cannot be matched to a Swete verse
# number safely. Chapter-level lookup still prints the Swete chapter(s).
VERSE_UNRELIABLE = {
    ("01-genesis", 2): "KJV Gen 2:25 is Swete Gen 3:1.",
    ("01-genesis", 3): "Swete Gen 3:1 is KJV Gen 2:25, so the verses are offset.",
    ("01-genesis", 5): "KJV Gen 5:32 is Swete Gen 6:1.",
    ("01-genesis", 6): "Swete Gen 6:1 is KJV Gen 5:32, so the verses are offset.",
    ("04-numbers", 12): "KJV Num 12:16 is Swete Num 13:1.",
    ("04-numbers", 13): "Swete Num 13:1 is KJV Num 12:16, so the verses are offset.",
    ("04-numbers", 16): "Hebrew/Swete chapter division around Num 16:36-17:13 differs from KJV.",
    ("04-numbers", 17): "Hebrew/Swete chapter division around Num 16:36-17:13 differs from KJV.",
    ("09-1-samuel", 23): "KJV 1 Sam 23:29 is Swete 1 Kingdoms 24:1.",
    ("09-1-samuel", 24): "Swete 1 Kingdoms 24:1 is KJV 1 Sam 23:29, so the verses are offset.",
    ("22-song-of-solomon", 4): "KJV Song 4:16 is Swete Cant 5:1.",
    ("22-song-of-solomon", 5): "Swete Cant 5:1 is KJV Song 4:16, so the verses are offset.",
    ("22-song-of-solomon", 6): "KJV Song 6:13 is Swete Cant 7:1.",
    ("22-song-of-solomon", 7): "Swete Cant 7:1 is KJV Song 6:13, so the verses are offset.",
    ("27-daniel", 3): "Swete Daniel (Theodotion) 3 includes the Greek additions, so verses after 3:23 are numbered differently from KJV.",
    ("27-daniel", 4): "KJV Dan 4:1-3 are Swete Dan 3:98-100, so Swete Dan 4:1 is KJV Dan 4:4.",
    ("28-hosea", 13): "KJV Hos 13:16 is Swete Hos 14:1.",
    ("28-hosea", 14): "Swete Hos 14:1 is KJV Hos 13:16, so the verses are offset.",
    ("32-jonah", 1): "KJV Jonah 1:17 is Swete Jonah 2:1.",
    ("32-jonah", 2): "Swete Jonah 2:1 is KJV Jonah 1:17, so the verses are offset.",
}

# Chapter-level notes for books/ranges where Swete's arrangement differs.
CHAPTER_NOTES = {
    "02-exodus": {
        range(36, 40): "In the LXX the tabernacle account (Exodus 36-39) is arranged differently from the Hebrew/KJV, so the Swete chapter with the same number is not the same material.",
    },
    "11-1-kings": {
        range(20, 22): "In the LXX, 3 Kingdoms 20 is KJV 1 Kings 21 (Naboth) and 3 Kingdoms 21 is KJV 1 Kings 20.",
    },
    "17-esther": {
        range(1, 11): "Greek Esther contains additions (lettered verses and a prologue) that are not in the Hebrew; they are printed and marked [LXX addition].",
    },
    "27-daniel": {
        range(1, 13): "Daniel is printed from Theodotion's version, the form used in most Greek manuscripts; the Old Greek version is a separate file. Greek additions (Susanna, Bel and the Dragon, additions in chapter 3) are not in the Hebrew.",
    },
}


class LookupError_(Exception):
    def __init__(self, message, code=3):
        super().__init__(message)
        self.code = code


def data_dir(override=None):
    return override or os.environ.get("LXX_SWETE_DIR") or DEFAULT_DATA_DIR


def resolve_book(name):
    key = name.strip().lower().replace("_", "-").replace(" ", "-")
    if key in BOOKS:
        return key
    for slug, (eng, _, _) in BOOKS.items():
        if key == slug[3:] or key == eng.lower().replace(" ", "-"):
            return slug
    m = re.fullmatch(r"(\d{1,2})", key)
    if m:
        for slug in BOOKS:
            if int(slug[:2]) == int(m.group(1)):
                return slug
    raise LookupError_(f"Unknown book '{name}'. Use --list-books to see the Old Testament slugs.", 2)


_CACHE = {}


def load_book(path):
    """Return OrderedDict ref -> text, in file order. ref is (chapter, verse_label)."""
    if path in _CACHE:
        return _CACHE[path]
    if not os.path.isfile(path):
        raise LookupError_(f"Swete data file not found: {path}", 4)
    refs = OrderedDict()
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if not line.strip():
                continue
            ref, _, word = line.partition(" ")
            parts = ref.split(".")
            if len(parts) != 3:
                continue
            refs.setdefault((parts[1], parts[2]), []).append(word)
    out = OrderedDict((k, " ".join(v)) for k, v in refs.items())
    _CACHE[path] = out
    return out


def chapter_units(book, chapter):
    """Units of one Swete chapter in file order: list of (label, text)."""
    return [(v, t) for (c, v), t in book.items() if c == str(chapter)]


def vkey(label):
    m = re.match(r"(\d+)(.*)", label)
    if not m:
        return (10**6, label)
    return (int(m.group(1)), m.group(2))


def is_addition(label):
    return not label.isdigit()


# ---------------------------------------------------------------- Psalms

def kjv_psalm_targets(k):
    """KJV psalm -> list of (lxx_psalm, portion) where portion is None or a tag."""
    if not 1 <= k <= 150:
        raise LookupError_(f"Psalms has 150 chapters in KJV numbering (Psalm 151 is LXX only); got {k}.", 2)
    if k <= 8:
        return [(k, None)]
    if k == 9:
        return [(9, "kjv9")]
    if k == 10:
        return [(9, "kjv10")]
    if k <= 113:
        return [(k - 1, None)]
    if k == 114:
        return [(113, "kjv114")]
    if k == 115:
        return [(113, "kjv115")]
    if k == 116:
        return [(114, None), (115, None)]
    if k <= 146:
        return [(k - 1, None)]
    if k == 147:
        return [(146, None), (147, None)]
    return [(k, None)]


def psalm_units(book, psalm):
    """Return (title_units, body) for a Swete psalm.

    body is a list of (number, text, note). Handles the digitization quirk in
    which a superscription at the start of a psalm carries the previous psalm's
    last verse number, sometimes followed by the verse of this psalm that has
    that same number.
    """
    units = chapter_units(book, psalm)
    if not units:
        return [], []
    notes = []
    title = []
    body = OrderedDict()
    first_label, first_text = units[0]
    rest = units[1:]
    if first_label != "1":
        labels_after = {v for v, _ in rest}
        if first_label in labels_after or not first_label.isdigit():
            title.append(("title", first_text))
            rest_units = rest
        else:
            t, rest_text = split_misplaced_title(first_text)
            title.append(("title", t))
            if rest_text:
                body[int(first_label)] = (rest_text, "restored from the misplaced superscription label")
            rest_units = rest
    else:
        rest_units = units
    for v, t in rest_units:
        if v.isdigit():
            body[int(v)] = (t, None)
        else:
            body[v] = (t, None)
    # verse 48 of Swete Psalm 88 is labelled 84
    if psalm == 88 and 84 in body and 48 not in body:
        body[48] = (body.pop(84)[0], "labelled 84 in the Swete data")
    ordered = sorted(body.items(), key=lambda kv: vkey(str(kv[0])))
    return title, [(k, v[0], v[1]) for k, v in ordered]


# Number of leading Swete verse numbers that are superscription only, for
# psalms whose superscription is stored under verse 1 (checked against the
# Swete data). Psalms whose superscription is stored under a misplaced label
# keep body numbering equal to KJV. Psalms 10, 13, 65, 70 and 125 have the
# superscription joined to the first body verse, so their numbering matches KJV.
PSALM_TITLE_VERSES = {p: 1 for p in (
    3, 4, 5, 6, 7, 8, 9, 11, 12, 17, 18, 19, 20, 21, 29, 30, 33, 35, 37, 38,
    39, 40, 41, 43, 44, 45, 46, 47, 48, 52, 54, 55, 56, 57, 58, 60, 61, 62,
    63, 64, 66, 67, 68, 69, 74, 75, 76, 79, 80, 82, 83, 84, 87, 88, 91, 101,
    107, 139, 141,
)}
PSALM_TITLE_VERSES.update({50: 2, 51: 2, 53: 2, 59: 2})


TITLE_WORDS = re.compile(
    r"(ψαλμ|φαλμ|τέλος|τἔλος|τελος|ᾠδ|ὠδ|δαυε|ἀσάφ|συνέσεως|συνέσε|προσευχ|στηλογρ|"
    r"ἀλληλου|αλληλου|ἁλληλου|ὕμνοις|αναβαθμ|ἀναβαθμ|ἰδιθο|αἶνος|αἶγος|σολομών|ἐξομολόγησιν)",
    re.IGNORECASE,
)


def split_misplaced_title(text):
    """Split a leading superscription from a verse stored together with it."""
    cuts = [m.end() for m in re.finditer(r"[.;]\s+", text)]
    bounds = [0] + cuts + [len(text)]
    title_end = 0
    for i in range(len(bounds) - 1):
        a, b = bounds[i], bounds[i + 1]
        piece = text[a:b].strip()
        if not piece:
            continue
        if i == 0 or _is_title_piece(piece):
            title_end = b
        else:
            break
    rest = text[title_end:].strip()
    return text[:title_end].strip(), (rest or None)


def _is_title_piece(piece):
    words = piece.split()
    if len(words) > 6:
        return False
    return bool(TITLE_WORDS.search(piece) or re.search(
        r"ἀγγαίου|ζαχαρίου|σαββάτ|διδαχήν|χρισθῆναι|γολιάδ|ἐξοδίου", piece, re.I))


def psalm_lookup(book, k, verse):
    targets = kjv_psalm_targets(k)
    if k in (116, 147) and verse is not None:
        if k == 116:
            note = "KJV Psalm 116 is Swete Psalm 114 (verses 1-9) plus Swete Psalm 115 (verses 10-19)."
            lp, tv = (114, verse) if verse <= 9 else (115, verse - 9)
        else:
            note = "KJV Psalm 147 is Swete Psalm 146 (verses 1-11) plus Swete Psalm 147 (verses 12-20)."
            lp, tv = (146, verse) if verse <= 11 else (147, verse - 11)
        _, body = psalm_units(book, lp)
        bm = {kk: (t, n) for kk, t, n in body}
        if tv not in bm:
            raise LookupError_(
                f"KJV Psalm {k}:{verse} maps to Swete Psalm {lp}:{tv}, which has no separate entry "
                f"(it may be absent or joined to a neighbouring verse). Chapter lookup: lxx_lookup.py 19-psalms {k}", 3)
        return [(lp, [(str(tv), bm[tv][0], bm[tv][1])])], [note, f"KJV Psalm {k}:{verse} = Swete Psalm {lp}:{tv}."]
    out = []
    notes = []
    for lxx_p, portion in targets:
        units = chapter_units(book, lxx_p)
        title, body = psalm_units(book, lxx_p)
        starts1 = bool(units) and units[0][0] == "1"
        tcount = 0 if title else PSALM_TITLE_VERSES.get(lxx_p, 0)
        body_map = {kk: (t, n) for kk, t, n in body}
        if portion == "kjv9":
            sel = [x for x in body if isinstance(x[0], int) and x[0] <= 21]
            notes.append("KJV Psalm 9 is Swete Psalm 9:2-21 (Swete 9:1 is the superscription).")
        elif portion == "kjv10":
            sel = [x for x in body if isinstance(x[0], int) and x[0] >= 22]
            notes.append("KJV Psalm 10 is Swete Psalm 9:22-39 (the LXX joins Psalms 9 and 10).")
        elif portion == "kjv114":
            sel = [x for x in body if isinstance(x[0], int) and x[0] <= 8]
            notes.append("KJV Psalm 114 is Swete Psalm 113:1-8 (the LXX joins Psalms 114 and 115).")
        elif portion == "kjv115":
            sel = [x for x in body if isinstance(x[0], int) and x[0] >= 9]
            notes.append("KJV Psalm 115 is Swete Psalm 113:9-26 (the LXX joins Psalms 114 and 115).")
        else:
            sel = [x for x in body]
            if lxx_p != k:
                notes.append(f"KJV Psalm {k} is Swete Psalm {lxx_p}.")
        if lxx_p == 151:
            pass
        if verse is None:
            lines = []
            if portion in (None, "kjv9"):
                for _, tt in title:
                    lines.append(("title", tt, "superscription"))
            if portion is None and starts1 and tcount:
                for kk, t, n in body:
                    if isinstance(kk, int) and kk <= tcount:
                        lines.append(("title", t, "superscription"))
            for kk, t, n in sel:
                if portion is None and starts1 and tcount and isinstance(kk, int) and kk <= tcount:
                    continue
                lines.append((str(kk), t, n))
            out.append((lxx_p, lines))
            if tcount:
                notes.append(f"In Swete Psalm {lxx_p} the superscription is numbered as verse {', '.join(str(i) for i in range(1, tcount+1))}; KJV verse n corresponds to Swete verse n+{tcount}.")
            elif title or (starts1 and not tcount):
                notes.append(f"Swete Psalm {lxx_p} body verse numbers correspond to KJV verse numbers.")
            missing = _missing_body(sel, body_map)
            if missing:
                notes.append(f"Swete Psalm {lxx_p} has no separate entry for verse(s) {', '.join(map(str, missing))} (absent or joined to a neighbouring verse in the digitization).")
        else:
            # verse lookup
            if portion in ("kjv9", "kjv10", "kjv114", "kjv115"):
                target = _split_psalm_verse(portion, verse, tcount)
            else:
                target = verse + tcount
            if portion == "kjv147part":
                pass
            found = body_map.get(target)
            if found is None:
                raise LookupError_(
                    f"KJV Psalm {k}:{verse} maps to Swete Psalm {lxx_p}:{target}, which has no separate entry in the Swete data "
                    f"(it may be absent or joined to a neighbouring verse). Chapter lookup: lxx_lookup.py 19-psalms {k}", 3)
            label = str(target)
            out.append((lxx_p, [(label, found[0], found[1])]))
            if verse == 1 and (title or tcount):
                tt = [t for _, t in title]
                if tcount:
                    tt += [t for kk, t, _ in body if isinstance(kk, int) and kk <= tcount]
                if tt:
                    notes.append("KJV verse 1 includes the superscription; the Swete superscription is: " + " ".join(tt))
            notes.append(f"KJV Psalm {k}:{verse} = Swete Psalm {lxx_p}:{target}.")
    if k == 147 and verse is not None:
        # KJV 147 = Swete 146 (vv 1-11) + Swete 147 (vv 12-20)
        out = []
        notes = ["KJV Psalm 147 is Swete Psalm 146 (verses 1-11) plus Swete Psalm 147 (verses 12-20)."]
        if verse <= 11:
            lp, tv = 146, verse
        else:
            lp, tv = 147, verse - 11
        _, body = psalm_units(book, lp)
        bm = {kk: (t, n) for kk, t, n in body}
        if tv not in bm:
            raise LookupError_(f"Swete Psalm {lp}:{tv} has no separate entry.", 3)
        out.append((lp, [(str(tv), bm[tv][0], bm[tv][1])]))
        notes.append(f"KJV Psalm 147:{verse} = Swete Psalm {lp}:{tv}.")
    if k == 116 and verse is not None:
        out = []
        notes = ["KJV Psalm 116 is Swete Psalm 114 (verses 1-9) plus Swete Psalm 115 (verses 10-19)."]
        if verse <= 9:
            lp, tv = 114, verse
        else:
            lp, tv = 115, verse - 9
        _, body = psalm_units(book, lp)
        bm = {kk: (t, n) for kk, t, n in body}
        if tv not in bm:
            raise LookupError_(f"Swete Psalm {lp}:{tv} has no separate entry (it may be joined to a neighbouring verse).", 3)
        out.append((lp, [(str(tv), bm[tv][0], bm[tv][1])]))
        notes.append(f"KJV Psalm 116:{verse} = Swete Psalm {lp}:{tv}.")
    if k == 147 and verse is None:
        notes.append("KJV Psalm 147 is Swete Psalm 146 (verses 1-11) plus Swete Psalm 147 (verses 12-20).")
    if k == 116 and verse is None:
        notes.append("KJV Psalm 116 is Swete Psalm 114 (verses 1-9) plus Swete Psalm 115 (verses 10-19).")
    return out, notes


def _missing_body(sel, body_map):
    nums = sorted(x for x in sel if isinstance(x, int))
    if not nums:
        return []
    return [n for n in range(nums[0], nums[-1] + 1) if n not in body_map]


def _split_psalm_verse(portion, verse, tcount):
    if portion == "kjv9":
        return verse + 1  # superscription is Swete 9:1
    if portion == "kjv10":
        return verse + 21
    if portion == "kjv114":
        return verse
    if portion == "kjv115":
        return verse + 8
    return verse


# ---------------------------------------------------------------- Jeremiah

def jeremiah_segments(ch, verse):
    """Return list of (swete_chapter, verse_or_None, lo, hi, note)."""
    if ch <= 24 or ch == 52:
        return [(ch, verse, None, None, None)]
    if ch == 25:
        if verse is None:
            return [(25, None, 1, 13, "KJV Jer 25:1-13 is Swete Jer 25:1-13."),
                    (32, None, None, None, "KJV Jer 25:15-38 (the cup of wrath) is Swete Jer 32. KJV Jer 25:14 has no counterpart in the LXX.")]
        if verse <= 13:
            return [(25, verse, None, None, None)]
        if verse == 14:
            raise LookupError_("KJV Jer 25:14 has no counterpart in the Septuagint.", 3)
        return [(32, verse - 14, None, None, "KJV Jer 25:15-38 is Swete Jer 32:1-24.")]
    if 26 <= ch <= 43:
        return [(ch + 7, verse, None, None, f"KJV Jer {ch} is Swete Jer {ch + 7}.")]
    if ch == 44:
        return [(51, verse, 1, 30, "KJV Jer 44 is Swete Jer 51:1-30.")]
    if ch == 45:
        if verse is None:
            return [(51, None, 31, 35, "KJV Jer 45 (Baruch) is Swete Jer 51:31-35.")]
        return [(51, verse + 30, None, None, "KJV Jer 45 is Swete Jer 51:31-35.")]
    if ch == 46:
        if verse is None:
            return [(26, None, 2, None, "KJV Jer 46 (Egypt) is Swete Jer 26:2-28; Swete 26:1 is a heading about Elam.")]
        return [(26, verse + 1, None, None, "KJV Jer 46 is Swete Jer 26, offset by 1 (Swete 26:1 is a heading about Elam).")]
    if ch == 47:
        return [(29, verse, 1, 7, "KJV Jer 47 (Philistines) is Swete Jer 29:1-7.")]
    if ch == 48:
        return [(31, verse, None, None, "KJV Jer 48 (Moab) is Swete Jer 31.")]
    if ch == 49:
        parts = [
            (1, 6, 30, 0, "Ammon: KJV 49:1-6 = Swete 30:1-5 (verse alignment approximate)"),
            (7, 22, 29, 1, "Edom: KJV 49:7-22 = Swete 29:8-23"),
            (23, 27, 30, -11, "Damascus: KJV 49:23-27 = Swete 30:12-16"),
            (28, 33, 30, -22, "Kedar/Hazor: KJV 49:28-33 = Swete 30:6-11"),
            (34, 39, 25, -20, "Elam: KJV 49:34-39 = Swete 25:14-19"),
        ]
        if verse is None:
            res = []
            for lo, hi, sc, off, note in parts:
                res.append((sc, None, lo + off, hi + off, note))
            return res
        for lo, hi, sc, off, note in parts:
            if lo <= verse <= hi:
                if lo == 1:
                    raise LookupError_(
                        "KJV Jer 49:1-6 (Ammon) corresponds to Swete Jer 30:1-5, but the verse alignment is not one-to-one. "
                        "Run the chapter lookup to see Swete Jer 30:1-5.", 3)
                return [(sc, verse + off, None, None, note)]
        raise LookupError_(f"Jeremiah 49 has 39 verses; got {verse}.", 2)
    if ch == 50:
        return [(27, verse, None, None, "KJV Jer 50 (Babylon) is Swete Jer 27.")]
    if ch == 51:
        return [(28, verse, None, None, "KJV Jer 51 (Babylon) is Swete Jer 28.")]
    raise LookupError_(f"Jeremiah has 52 chapters; got {ch}.", 2)


# ---------------------------------------------------------------- Proverbs

def proverbs_segments(ch, verse):
    if ch <= 23 or 25 <= ch <= 28:
        return [(ch, verse, None, None, None)]
    if ch == 24:
        if verse is None:
            return [(24, None, 1, 22, "KJV Prov 24:1-22 = Swete Prov 24:1-22."),
                    (24, None, 38, 49, "KJV Prov 24:23-34 = Swete Prov 24:38-49.")]
        if verse <= 22:
            return [(24, verse, None, None, None)]
        if verse <= 34:
            return [(24, verse + 15, None, None, "KJV Prov 24:23-34 = Swete Prov 24:38-49.")]
        raise LookupError_(f"Proverbs 24 has 34 verses; got {verse}.", 2)
    if ch == 29:
        if verse is None or verse <= 27:
            return [(29, verse, 1, 27, "KJV Prov 29 = Swete Prov 29:1-27.")]
        raise LookupError_(f"Proverbs 29 has 27 verses; got {verse}.", 2)
    if ch == 30:
        if verse is None:
            return [(24, None, 24, 37, "KJV Prov 30:1-14 (Agur) = Swete Prov 24:24-37."),
                    (24, None, 50, 68, "KJV Prov 30:15-33 = Swete Prov 24:50-68.")]
        if verse <= 14:
            return [(24, verse + 23, None, None, "KJV Prov 30:1-14 = Swete Prov 24:24-37.")]
        if verse <= 33:
            return [(24, verse + 35, None, None, "KJV Prov 30:15-33 = Swete Prov 24:50-68.")]
        raise LookupError_(f"Proverbs 30 has 33 verses; got {verse}.", 2)
    if ch == 31:
        if verse is None:
            return [(24, None, 69, 77, "KJV Prov 31:1-9 (Lemuel) = Swete Prov 24:69-77."),
                    (29, None, 28, 49, "KJV Prov 31:10-31 (the virtuous woman) = Swete Prov 29:28-49.")]
        if verse <= 9:
            return [(24, verse + 68, None, None, "KJV Prov 31:1-9 = Swete Prov 24:69-77.")]
        if verse <= 31:
            return [(29, verse + 18, None, None, "KJV Prov 31:10-31 = Swete Prov 29:28-49.")]
        raise LookupError_(f"Proverbs 31 has 31 verses; got {verse}.", 2)
    raise LookupError_(f"Proverbs has 31 chapters; got {ch}.", 2)


# ---------------------------------------------------------------- Exodus 36-39

def exodus_segments(ch):
    table = {
        36: [(36, 1, 7, "KJV Exod 36:1-7 (the craftsmen) = Swete Exod 36:1-7."),
             (37, 1, 6, "KJV Exod 36:8-38 (curtains, frames, veil) = Swete Exod 37:1-6, where the material is condensed.")],
        37: [(38, 1, 17, "KJV Exod 37 (ark, table, lampstand, incense altar) = Swete Exod 38:1-17, in a different order.")],
        38: [(37, 7, None, "KJV Exod 38 (court) = Swete Exod 37:7-21."),
             (38, 18, None, "Swete Exod 38:18-27 continues the court and its vessels."),
             (39, 1, 11, "KJV Exod 38:21-31 (the metals account) = Swete Exod 39:1-11.")],
        39: [(36, 8, None, "KJV Exod 39 (the priestly garments) = Swete Exod 36:8-40."),
             (39, 12, None, "Swete Exod 39:12-23 includes the bringing of the work to Moses.")],
    }
    return table[ch]


# ---------------------------------------------------------------- generic

def simple_segments(slug, ch, verse):
    if slug == "15-ezra":
        return [(ch, verse, None, None, None)]
    if slug == "16-nehemiah":
        return [(ch + 10, verse, None, None, f"KJV Nehemiah {ch} is Swete Esdras B {ch + 10}.")]
    if slug == "11-1-kings" and ch in (20, 21):
        other = 41 - ch
        return [(other, verse, None, None, f"KJV 1 Kings {ch} is Swete 3 Kingdoms {other}.")]
    if slug == "03-leviticus" and ch == 6:
        return [(6, verse, 1, 30, "KJV Lev 6 = Swete Lev 6:1-30.")]
    if slug == "03-leviticus" and ch == 7:
        if verse is None:
            return [(6, None, 31, 40, "KJV Lev 7:1-10 = Swete Lev 6:31-40."),
                    (7, None, 1, 27, "KJV Lev 7:11-38 = Swete Lev 7:1-27.")]
        if verse <= 10:
            return [(6, verse + 30, None, None, "KJV Lev 7:1-10 = Swete Lev 6:31-40.")]
        return [(7, verse - 10, None, None, "KJV Lev 7:11-38 = Swete Lev 7:1-27.")]
    return [(ch, verse, None, None, None)]


def select(units, verse, lo, hi):
    picked = []
    for label, text in units:
        if verse is not None:
            if label == str(verse):
                picked.append((label, text, None))
            elif is_addition(label) and label.startswith(str(verse)) and not label[len(str(verse)):][:1].isdigit():
                picked.append((label, text, "LXX addition"))
            continue
        if lo is None and hi is None:
            picked.append((label, text, "LXX addition" if is_addition(label) else None))
            continue
        if not label[:1].isdigit():
            picked.append((label, text, "LXX addition"))
            continue
        n = vkey(label)[0]
        if (lo is None or n >= lo) and (hi is None or n <= hi):
            picked.append((label, text, "LXX addition" if is_addition(label) else None))
    return picked


def lookup(slug, chapter, verse, ddir):
    if slug in UNAVAILABLE:
        raise LookupError_(UNAVAILABLE[slug], 3)
    name, fname, label = BOOKS[slug]
    if fname is None:
        raise LookupError_(f"{name} is not available.", 3)
    book = load_book(os.path.join(ddir, fname))
    notes = []
    blocks = []
    if slug == "19-psalms":
        blocks, notes = psalm_lookup(book, chapter, verse)
        return name, label, blocks, notes
    if slug == "24-jeremiah":
        segs = jeremiah_segments(chapter, verse)
    elif slug == "20-proverbs":
        segs = proverbs_segments(chapter, verse)
    elif slug == "02-exodus" and 36 <= chapter <= 39:
        if verse is not None:
            raise LookupError_(
                "Exodus 36-39 is arranged differently in the LXX, so a KJV verse cannot be matched to a Swete verse reliably. "
                f"Run the chapter lookup to see the corresponding Swete passages: lxx_lookup.py 02-exodus {chapter}", 3)
        for sc, lo, hi, note in exodus_segments(chapter):
            units = chapter_units(book, sc)
            picked = select(units, None, lo, hi)
            blocks.append((sc, [(a, b, c) for a, b, c in picked]))
            notes.append(note)
        notes.append("Verse numbers are Swete's own; they do not correspond one-to-one to KJV verses here.")
        return name, label, blocks, notes
    else:
        segs = simple_segments(slug, chapter, verse)

    unreliable = VERSE_UNRELIABLE.get((slug, chapter))
    if verse is not None and unreliable and not (slug == "27-daniel" and chapter == 3 and verse <= 23):
        raise LookupError_(
            f"Verse-level mapping for {name} {chapter} is not reliable: {unreliable} "
            f"Run the chapter lookup instead: lxx_lookup.py {slug} {chapter}", 3)

    for sc, sv, lo, hi, note in segs:
        units = chapter_units(book, sc)
        if not units and not any(c == str(sc) for c, _ in book):
            raise LookupError_(f"{name} {chapter}: Swete chapter {sc} is not present in the local data.", 3)
        if verse is not None:
            picked = select(units, sv, None, None)
            if not picked and slug == "27-daniel" and chapter == 12 and verse >= 5:
                og_path = os.path.join(ddir, "56.Daniel_translatio_Graeca.txt")
                og = load_book(og_path) if os.path.isfile(og_path) else {}
                ou = [(a, b) for a, b in chapter_units(og, 12) if a == str(verse)]
                if ou:
                    return name, label, [("OG 12", [(a, b, "Old Greek version") for a, b in ou])], [
                        f"The Swete Theodotion file ends at Daniel 12:4, so Daniel 12:{verse} is not in that file.",
                        "Shown from the Old Greek version of Daniel as a separate witness, labelled OG.",
                    ]
            if not picked:
                raise LookupError_(
                    f"{name} {chapter}:{verse} maps to Swete {label} {sc}:{sv}, which is not present in the Swete data "
                    f"(the LXX may omit it or join it to a neighbouring verse). Chapter lookup: lxx_lookup.py {slug} {chapter}", 3)
        else:
            picked = select(units, None, lo, hi)
            if not picked:
                raise LookupError_(f"{name} {chapter}: no Swete text found for chapter {sc}.", 3)
        blocks.append((sc, picked))
        if note:
            notes.append(note)
    for rng, note in CHAPTER_NOTES.get(slug, {}).items():
        if chapter in rng and note not in notes:
            notes.append(note)
    if verse is None and slug == "17-esther" and chapter == 1:
        pro = [(v, t) for (c, v), t in book.items() if c == "prologue"]
        if pro:
            blocks.insert(0, ("prologue", [(v, t, "LXX addition (prologue)") for v, t in pro]))
    if slug == "27-daniel" and chapter == 12:
        have = {a for _, lines in blocks for a, _, _ in lines}
        if not {"5", "13"} <= have:
            notes.append("The Swete Theodotion file ends at Daniel 12:4, so 12:5-13 are not in that file.")
            og_path = os.path.join(ddir, "56.Daniel_translatio_Graeca.txt")
            if os.path.isfile(og_path):
                og = load_book(og_path)
                ou = chapter_units(og, 12)
                if verse is None:
                    blocks.append(("OG 12", [(a, b, "Old Greek version") for a, b in ou]))
                elif str(verse) in {a for a, _ in ou}:
                    blocks.append(("OG 12", [(a, b, "Old Greek version") for a, b in ou if a == str(verse)]))
                notes.append("Daniel 12 from the Old Greek version is shown as a separate witness, labelled OG.")
    if verse is not None and unreliable:
        notes.append(unreliable)
    return name, label, blocks, notes


def format_result(slug, chapter, verse, name, label, blocks, notes):
    ref = f"{name} {chapter}" + (f":{verse}" if verse is not None else "")
    lines = [f"KJV reference: {ref} ({slug})", f"Swete witness: {label}"]
    for n in dict.fromkeys(notes):
        lines.append(f"Note: {n}")
    for sc, items in blocks:
        lines.append(f"--- Swete {label} {sc} ---")
        for lab, text, note in items:
            tag = f" [{note}]" if note else ""
            lines.append(f"{sc}:{lab}{tag}  {text}")
    return "\n".join(lines)


def list_books(ddir):
    rows = []
    for slug, (name, fname, label) in BOOKS.items():
        if slug in UNAVAILABLE:
            status = "unavailable: not in the Swete data"
        else:
            status = "ok" if os.path.isfile(os.path.join(ddir, fname)) else "data file missing"
        rows.append(f"{slug:22} {name:16} {label or '-':28} {status}")
    return "\n".join(rows)


def self_test(ddir):
    cases = [
        ("01-genesis", 1, None, ["1:1"]),
        ("19-psalms", 23, None, ["Swete Psalm 22"]),
        ("19-psalms", 23, 1, ["Swete Psalm 22:1"]),
        ("24-jeremiah", 31, None, ["Swete Jer 38"]),
        ("39-malachi", 4, None, ["4:1"]),
        ("09-1-samuel", 17, None, ["1 Kingdoms"]),
        ("11-1-kings", 20, None, ["3 Kingdoms 21"]),
        ("16-nehemiah", 1, None, ["Esdras B 11"]),
        ("29-joel", 3, None, ["3:1"]),
        ("20-proverbs", 31, 10, ["29:28"]),
    ]
    failures = 0
    for slug, ch, v, expect in cases:
        try:
            name, label, blocks, notes = lookup(slug, ch, v, ddir)
            text = format_result(slug, ch, v, name, label, blocks, notes)
            ok = all(e in text for e in expect) and any(items for _, items in blocks)
        except LookupError_ as e:
            text = str(e)
            ok = False
        failures += not ok
        print(f"{'PASS' if ok else 'FAIL'} {slug} {ch}" + (f":{v}" if v else ""))
    # expected refusals
    for slug, ch, v in [("21-ecclesiastes", 1, None), ("02-exodus", 37, 1), ("40-matthew", 1, None)]:
        try:
            if slug not in BOOKS:
                resolve_book(slug)
            lookup(slug, ch, v, ddir)
            ok = False
        except LookupError_:
            ok = True
        failures += not ok
        print(f"{'PASS' if ok else 'FAIL'} refusal {slug} {ch}" + (f":{v}" if v else ""))
    print("self-test:", "ok" if failures == 0 else f"{failures} failure(s)")
    return 0 if failures == 0 else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="Look up Swete Septuagint Greek by Open Scripture English OT slug and KJV reference.")
    ap.add_argument("book", nargs="?")
    ap.add_argument("chapter", nargs="?", type=int)
    ap.add_argument("verse", nargs="?", type=int)
    ap.add_argument("--list-books", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--data-dir")
    args = ap.parse_args(argv)
    ddir = data_dir(args.data_dir)
    try:
        if args.list_books:
            print(list_books(ddir))
            return 0
        if args.self_test:
            return self_test(ddir)
        if not args.book or args.chapter is None:
            ap.print_usage()
            return 2
        slug = resolve_book(args.book)
        name, label, blocks, notes = lookup(slug, args.chapter, args.verse, ddir)
        print(format_result(slug, args.chapter, args.verse, name, label, blocks, notes))
        return 0
    except LookupError_ as e:
        print(f"Not mapped: {e}", file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
