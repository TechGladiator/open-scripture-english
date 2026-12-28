#!/usr/bin/env python3
"""Unit tests for scripts/validate.py (stdlib unittest only)."""

from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve()
SCRIPTS_DIR = HERE.parent.parent
REPO_ROOT = SCRIPTS_DIR.parent
sys.path.insert(0, str(SCRIPTS_DIR))

import validate as validator  # noqa: E402


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def make_fixture(
    root: Path,
    slug: str = "31-obadiah",
    *,
    with_sources: bool = False,
    with_progress: bool = False,
) -> dict:
    """Create a minimal valid one-chapter book fixture (verified by default)."""
    canon = validator.BOOK_BY_SLUG[slug]
    order, slug, name, testament, cch, cverses = canon
    assert cch == 1, "fixture helper only supports one-chapter books"
    verses = [
        {
            "verse": n,
            "text": f"{name} chapter one verse {n} declares the judgment of the LORD upon Edom.",
        }
        for n in range(1, cverses + 1)
    ]
    chapter_entry = {
        "chapter": 1,
        "verse_count": cverses,
        "verified": True,
        "translator_model": validator.EXPECTED_TRANSLATOR,
        "auditor_model": validator.EXPECTED_AUDITOR,
        "verified_at": "2026-12-28T00:00:00Z",
        "markdown": f"books/{slug}/1.md",
        "verses": copy.deepcopy(verses),
    }
    book_obj = {
        "schema_version": "1.0",
        "book": {
            "order": order,
            "id": slug.split("-", 1)[1].upper(),
            "name": name,
            "slug": slug,
            "testament": testament,
            "language": "en",
        },
        "chapters": [chapter_entry],
        "book_verified": True,
        "chapter_count": 1,
        "verse_count": cverses,
        "verified_chapters": 1,
        "verified_verses": cverses,
        "updated_at": "2026-12-28T00:00:00Z",
    }
    bdir = root / "books" / slug
    bdir.mkdir(parents=True)
    (bdir / "book.json").write_text(json.dumps(book_obj, indent=2, ensure_ascii=False), encoding="utf-8")
    md_lines = [f"# {name} 1", ""]
    md_lines += [f"**{v['verse']}** {v['text']}" for v in verses]
    (bdir / "1.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    # State files
    translation = {str(v["verse"]): v["text"] for v in verses}
    trans_obj = {
        "book": slug,
        "chapter": 1,
        "translation": translation,
        "model": validator.EXPECTED_TRANSLATOR,
        "created_at": "2026-12-28T00:00:00Z",
    }
    tpath = root / ".state" / "translations" / slug / "1.json"
    tpath.parent.mkdir(parents=True)
    tpath.write_text(json.dumps(trans_obj, ensure_ascii=False, indent=2), encoding="utf-8")

    canonical_json = json.dumps(translation, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    audit_obj = {
        "translator_model": validator.EXPECTED_TRANSLATOR,
        "auditor_model": validator.EXPECTED_AUDITOR,
        "verdict": "pass",
        "flags": {
            "doctrine_ok": True,
            "reverence_ok": True,
            "completeness_ok": True,
            "additions_removals": False,
        },
        "issues": [],
        "translation_sha256": sha(canonical_json),
    }
    apath = root / ".state" / "audits" / slug / "1.json"
    apath.parent.mkdir(parents=True)
    apath.write_text(json.dumps(audit_obj, ensure_ascii=False, indent=2), encoding="utf-8")

    if with_sources:
        make_full_synthetic_sources(root)

    if with_progress:
        progress = {
            "schema_version": "1.0",
            "task": "T-189",
            "status": "in_progress",
            "totals": {
                "books": 66,
                "books_verified": 1,
                "chapters": 1189,
                "chapters_verified": 1,
                "verses": 31102,
                "verses_verified": cverses,
            },
            "models": {
                "translator": validator.EXPECTED_TRANSLATOR,
                "auditor": validator.EXPECTED_AUDITOR,
            },
            "book_progress": [
                {
                    "order": order,
                    "slug": slug,
                    "status": "verified",
                    "verified": True,
                    "chapters_verified": 1,
                    "verses_verified": cverses,
                }
            ],
        }
        (root / "progress.json").write_text(json.dumps(progress, indent=2), encoding="utf-8")

    return {
        "book_obj": book_obj,
        "book_path": bdir / "book.json",
        "md_path": bdir / "1.md",
        "trans_path": tpath,
        "trans_obj": trans_obj,
        "audit_path": apath,
        "audit_obj": audit_obj,
        "translation": translation,
        "verses": verses,
        "slug": slug,
        "name": name,
    }


def make_full_synthetic_sources(root: Path) -> None:
    """Create a fully counted, structurally valid synthetic source corpus.

    Text is one original-language character per verse so the file stays tiny;
    the validator's structural/coverage checks are exercised over all 66 books.
    """
    # Construct chapter lengths that put special verses in their required
    # chapters while preserving each book's canonical chapter/verse totals.
    books = []
    specials = {
        "16-nehemiah": {7: 68},
        "42-luke": {17: 36},
        "44-acts": {8: 37, 15: 34, 24: 7},
    }
    for order, slug, name, testament, cch, cverses in validator.CANONICAL_BOOKS:
        req = specials.get(slug, {})
        lengths = [1] * cch
        for ch, v in req.items():
            lengths[ch - 1] = max(lengths[ch - 1], v)
        remaining = cverses - sum(lengths)
        assert remaining >= 0, (slug, remaining)
        lengths[0] += remaining
        assert sum(lengths) == cverses
        chapters = []
        for ch, nverses in enumerate(lengths, start=1):
            verses = []
            for v in range(1, nverses + 1):
                text = "\u05d0" if testament == "OT" else "\u03b1"
                refs = ["fixture:1:1"]
                if (slug, ch, v) == ("16-nehemiah", 7, 68):
                    refs = ["Ezra 2:66"]
                elif (slug, ch, v) == ("42-luke", 17, 36):
                    refs = ["Matthew 24:40"]
                elif (slug, ch, v) in (
                    ("44-acts", 8, 37),
                    ("44-acts", 15, 34),
                    ("44-acts", 24, 7),
                ):
                    refs = ["Textus Receptus"]
                verses.append({"verse": v, "text": text, "source_refs": refs})
            chapters.append({"chapter": ch, "verses": verses})
        books.append(
            {
                "order": order,
                "slug": slug,
                "name": name,
                "testament": testament,
                "chapters": chapters,
            }
        )
    src = root / "sources"
    src.mkdir(parents=True, exist_ok=True)
    source_path = src / "source_text.json"
    source_path.write_text(json.dumps({"books": books}, ensure_ascii=False), encoding="utf-8")
    (src / "README.md").write_text("Fixture source provenance notes.\n", encoding="utf-8")
    (src / "upstream_checksums.json").write_text(json.dumps({"fixture": "ok"}) + "\n", encoding="utf-8")
    digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
    (src / "SHA256SUMS").write_text(f"{digest}  source_text.json\n", encoding="utf-8")
    (root / "LICENSE").write_text("CC0 1.0 Universal\n", encoding="utf-8")
    (root / "README.md").write_text("Fixture README\n", encoding="utf-8")
    (root / "METHODOLOGY.md").write_text("Fixture methodology\n", encoding="utf-8")


class CanonicalTests(unittest.TestCase):
    def test_canonical_totals(self) -> None:
        books = validator.CANONICAL_BOOKS
        self.assertEqual(len(books), 66)
        self.assertEqual(sum(1 for b in books if b[3] == "OT"), 39)
        self.assertEqual(sum(1 for b in books if b[3] == "NT"), 27)
        self.assertEqual(sum(b[4] for b in books), 1189)
        self.assertEqual(sum(b[5] for b in books), 31102)
        self.assertEqual(sum(b[5] for b in books if b[3] == "OT"), 23145)
        self.assertEqual(sum(b[5] for b in books if b[3] == "NT"), 7957)
        self.assertEqual(len({b[1] for b in books}), 66)
        self.assertEqual([b[0] for b in books], list(range(1, 67)))
        self.assertEqual(validator.BOOK_BY_SLUG["54-1-timothy"][5], 113)
        self.assertEqual(validator.BOOK_BY_SLUG["55-2-timothy"][5], 83)
        self.assertEqual(validator.BOOK_BY_SLUG["58-hebrews"][4:], (13, 303))
        self.assertEqual(validator.BOOK_BY_SLUG["66-revelation"][4:], (22, 404))


class ValidatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_cli(self, *extra: str) -> tuple[int, dict]:
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "validate.py"), "--root", str(self.root), "--json", *extra],
            capture_output=True,
            text=True,
            timeout=60,
        )
        try:
            payload = json.loads(proc.stdout)
        except json.JSONDecodeError:
            self.fail(f"validator did not emit JSON (rc={proc.returncode}):\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}")
        return proc.returncode, payload

    def _rewrite_book(self, fx: dict, mutate_fn) -> None:
        obj = fx["book_obj"]
        mutate_fn(obj)
        fx["book_path"].write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")

    def _rewrite_markdown_from_book(self, fx: dict) -> None:
        obj = json.loads(fx["book_path"].read_text(encoding="utf-8"))
        verses = obj["chapters"][0]["verses"]
        lines = [f"# {fx['name']} 1", ""] + [f"**{v['verse']}** {v['text']}" for v in verses]
        fx["md_path"].write_text("\n".join(lines) + "\n", encoding="utf-8")

    def test_valid_minimal_fixture_passes_allow_incomplete(self) -> None:
        make_fixture(self.root)
        rep, result = validator.run_validation(self.root, allow_incomplete=True)
        self.assertFalse(rep.errors, rep.errors[:10])
        self.assertTrue(result["ok"])
        self.assertFalse(result["strict"])
        self.assertEqual(result["summary"]["books_verified"], 1)
        self.assertEqual(result["summary"]["verses_verified"], 21)
        self.assertEqual(result["summary"]["pending_books"], 65)

    def test_valid_fixture_with_full_sources_and_partial_progress(self) -> None:
        make_fixture(self.root, with_sources=True, with_progress=True)
        rep, result = validator.run_validation(self.root, allow_incomplete=True)
        self.assertFalse(rep.errors, rep.errors[:10])
        self.assertTrue(result["ok"])

    def test_strict_fails_incomplete_fixture(self) -> None:
        make_fixture(self.root)
        code, payload = self.run_cli()
        self.assertEqual(code, 1)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["strict"])
        joined = "\n".join(payload["errors"])
        self.assertIn("book_missing", joined)
        self.assertIn("progress_missing", joined)
        self.assertIn("sources", joined)

    def test_detects_missing_verse(self) -> None:
        fx = make_fixture(self.root)

        def mutate(obj: dict) -> None:
            ch = obj["chapters"][0]
            ch["verses"].pop()
            ch["verse_count"] = len(ch["verses"])
            obj["verified_verses"] = len(ch["verses"])
            obj["verse_count"] = len(ch["verses"])

        self._rewrite_book(fx, mutate)
        self._rewrite_markdown_from_book(fx)
        rep, result = validator.run_validation(self.root, allow_incomplete=True)
        self.assertFalse(result["ok"])
        joined = "\n".join(rep.errors)
        self.assertTrue(
            "book_verse_count" in joined or "book_verse_sum" in joined or "chapter_canonical" in joined,
            joined,
        )

    def test_detects_empty_verse(self) -> None:
        fx = make_fixture(self.root)

        def mutate(obj: dict) -> None:
            obj["chapters"][0]["verses"][0]["text"] = ""

        self._rewrite_book(fx, mutate)
        self._rewrite_markdown_from_book(fx)
        # Also mirror empty in state so only the quality check is isolated.
        t = fx["trans_obj"]
        t["translation"]["1"] = ""
        fx["trans_path"].write_text(json.dumps(t), encoding="utf-8")
        a = fx["audit_obj"]
        a["translation_sha256"] = sha(json.dumps(t["translation"], sort_keys=True, separators=(",", ":")))
        fx["audit_path"].write_text(json.dumps(a), encoding="utf-8")
        rep, result = validator.run_validation(self.root, allow_incomplete=True)
        self.assertFalse(result["ok"])
        self.assertIn("verse_empty", "\n".join(rep.errors))

    def test_detects_greek_leakage(self) -> None:
        fx = make_fixture(self.root)
        greek_text = "Obadiah verse one declares λόγος judgment."

        def mutate(obj: dict) -> None:
            obj["chapters"][0]["verses"][0]["text"] = greek_text

        self._rewrite_book(fx, mutate)
        self._rewrite_markdown_from_book(fx)
        rep, result = validator.run_validation(self.root, allow_incomplete=True)
        self.assertFalse(result["ok"])
        self.assertIn("verse_greek_leak", "\n".join(rep.errors))

    def test_detects_chatter(self) -> None:
        fx = make_fixture(self.root)
        chatter = "Here is the translation: Obadiah verse one declares judgment."

        def mutate(obj: dict) -> None:
            obj["chapters"][0]["verses"][0]["text"] = chatter

        self._rewrite_book(fx, mutate)
        self._rewrite_markdown_from_book(fx)
        rep, result = validator.run_validation(self.root, allow_incomplete=True)
        self.assertFalse(result["ok"])
        joined = "\n".join(rep.errors)
        self.assertIn("chatter_here_is", joined)
        self.assertIn("meta_translation", joined)

    def test_detects_hash_mismatch(self) -> None:
        fx = make_fixture(self.root)
        a = fx["audit_obj"]
        a["translation_sha256"] = "0" * 64
        fx["audit_path"].write_text(json.dumps(a), encoding="utf-8")
        rep, result = validator.run_validation(self.root, allow_incomplete=True)
        self.assertFalse(result["ok"])
        self.assertIn("state_audit_sha_mismatch", "\n".join(rep.errors))

    def test_detects_same_models(self) -> None:
        fx = make_fixture(self.root)
        a = fx["audit_obj"]
        a["auditor_model"] = a["translator_model"]
        fx["audit_path"].write_text(json.dumps(a), encoding="utf-8")
        rep, result = validator.run_validation(self.root, allow_incomplete=True)
        self.assertFalse(result["ok"])
        joined = "\n".join(rep.errors)
        self.assertIn("state_audit_models_same", joined)

    def test_detects_bad_markdown(self) -> None:
        fx = make_fixture(self.root)
        lines = fx["md_path"].read_text(encoding="utf-8").splitlines()
        lines[0] = "# Wrong Book 1"
        lines.append("Commentary: this is extra section text.")
        fx["md_path"].write_text("\n".join(lines) + "\n", encoding="utf-8")
        rep, result = validator.run_validation(self.root, allow_incomplete=True)
        self.assertFalse(result["ok"])
        joined = "\n".join(rep.errors)
        self.assertIn("chapter_markdown_heading", joined)
        self.assertIn("chapter_markdown_format", joined)

    def test_detects_markdown_text_mismatch(self) -> None:
        fx = make_fixture(self.root)
        text = fx["md_path"].read_text(encoding="utf-8").replace(
            "declares the judgment", "declares a different judgment", 1
        )
        fx["md_path"].write_text(text, encoding="utf-8")
        rep, result = validator.run_validation(self.root, allow_incomplete=True)
        self.assertFalse(result["ok"])
        self.assertIn("chapter_markdown_text_mismatch", "\n".join(rep.errors))

    def test_source_violation_fails_even_allow_incomplete(self) -> None:
        make_fixture(self.root, with_sources=True)
        src_path = self.root / "sources" / "source_text.json"
        text = src_path.read_text(encoding="utf-8")
        # Inject Latin/markup contamination into a source verse.
        data = json.loads(text)
        data["books"][0]["chapters"][0]["verses"][0]["text"] = "\u05d0 <w>latin</w>"
        src_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        # Update SHA256SUMS so only source quality check fails, not checksum.
        (self.root / "sources" / "SHA256SUMS").write_text(
            hashlib.sha256(src_path.read_bytes()).hexdigest() + "  source_text.json\n", encoding="utf-8"
        )
        rep, result = validator.run_validation(self.root, allow_incomplete=True)
        self.assertFalse(result["ok"])
        joined = "\n".join(rep.errors)
        self.assertIn("source_markup", joined)
        self.assertIn("source_note_or_markup", joined)

    def test_cc_by_license_and_xml_contamination_detected(self) -> None:
        make_fixture(self.root, with_sources=True)
        (self.root / "sources" / "LICENSE").write_text("CC BY-SA 4.0\n", encoding="utf-8")
        (self.root / "sources" / "morphhb.xml").write_text("<w>test</w>\n", encoding="utf-8")
        rep, result = validator.run_validation(self.root, allow_incomplete=True)
        self.assertFalse(result["ok"])
        joined = "\n".join(rep.errors)
        self.assertIn("sources_non_pd_license", joined)
        self.assertIn("sources_raw_morphhb_xml", joined)

    def test_real_workspace_allow_incomplete_runs(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "validate.py"), "--root", str(REPO_ROOT), "--allow-incomplete", "--json"],
            capture_output=True,
            text=True,
            timeout=120,
        )
        payload = json.loads(proc.stdout)
        self.assertIn("ok", payload)
        self.assertIn("summary", payload)


if __name__ == "__main__":
    unittest.main()
