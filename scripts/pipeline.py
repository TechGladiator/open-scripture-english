#!/usr/bin/env python3
"""T-189: resumable, rate-limit-aware Bible translation and cross-audit pipeline.

Translates source chapters with the local ``opencode`` CLI, cross-audits them
with a different auditor model, enforces structural checks, keeps per-chapter
state, and materializes markdown + JSON deliverables atomically.

Only the Python standard library is used.  Model calls go through
``scripts/opencode_client.py`` (``opencode run ...`` subprocesses).
"""

from __future__ import annotations

import argparse
import concurrent.futures as futures
import contextlib
import hashlib
import json
import logging
import os
import random
import re
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None  # type: ignore[assignment]

from opencode_client import (
    DuplicateKeyError,
    ModelCallError,
    ParseError,
    RateLimiter,
    call_model,
    extract_json_object,
    extract_text_from_events,
)

TASK_ID = "T-189"
SCHEMA_VERSION = 1

DEFAULT_TRANSLATOR_MODEL = "opencode/deepseek-v4.1-flash-free"
DEFAULT_AUDITOR_MODEL = "openrouter/openrouter/free"
DEFAULT_WORKERS = 6
DEFAULT_TIMEOUT = 180.0
DEFAULT_AUDIT_TIMEOUT = 240.0
DEFAULT_RETRY_MAX = 8
DEFAULT_IDLE_ROUNDS = 2
DEFAULT_MIN_INTERVAL = 0.5
DEFAULT_COOLDOWN_BASE = 15.0
DEFAULT_COOLDOWN_MAX = 300.0
DEFAULT_ROUND_SLEEP = 15.0
DEFAULT_MAX_STRUCTURAL_RETRIES = 3

MAX_VERSES_PER_CHUNK = 30
MAX_SOURCE_CHARS_PER_CHUNK = 4500
MAX_REVISION_CYCLES = 3
MAX_VERSE_CHARS = 8000

PROMPT_VERSION = "v1"
COMMANDS = ("run", "status", "verify-existing", "validate-state")


# ---------------------------------------------------------------------------
# Exceptions / config / paths
# ---------------------------------------------------------------------------

class PipelineError(RuntimeError):
    pass


class ConfigError(PipelineError):
    pass


@dataclass
class Config:
    root: Path
    source_path: Optional[Path] = None
    translator_model: str = DEFAULT_TRANSLATOR_MODEL
    auditor_model: str = DEFAULT_AUDITOR_MODEL
    workers: int = DEFAULT_WORKERS
    max_chapters: Optional[int] = None
    force: bool = False
    once: bool = False
    timeout: float = DEFAULT_TIMEOUT
    audit_timeout: float = DEFAULT_AUDIT_TIMEOUT
    retry_max: int = DEFAULT_RETRY_MAX
    idle_rounds: int = DEFAULT_IDLE_ROUNDS
    min_interval: float = DEFAULT_MIN_INTERVAL
    cooldown_base: float = DEFAULT_COOLDOWN_BASE
    cooldown_max: float = DEFAULT_COOLDOWN_MAX
    round_sleep: float = DEFAULT_ROUND_SLEEP
    max_structural_retries: int = DEFAULT_MAX_STRUCTURAL_RETRIES
    book_filter: Optional[list[str]] = None
    chapter_filter: Optional[list[int]] = None
    runner: Optional[Callable[..., Any]] = None
    sleep_fn: Callable[[float], None] = time.sleep
    updated_by: Optional[str] = None

    def __post_init__(self) -> None:
        self.root = Path(self.root).expanduser().resolve()
        if self.source_path is None:
            self.source_path = self.root / "sources" / "source_text.json"
        else:
            self.source_path = Path(self.source_path).expanduser()

    # Paths -----------------------------------------------------------------
    @property
    def state_dir(self) -> Path:
        return self.root / ".state"

    @property
    def translations_dir(self) -> Path:
        return self.state_dir / "translations"

    @property
    def audits_dir(self) -> Path:
        return self.state_dir / "audits"

    @property
    def locks_dir(self) -> Path:
        return self.state_dir / "locks"

    @property
    def sandbox_dir(self) -> Path:
        return self.state_dir / "llm_sandbox"

    @property
    def books_dir(self) -> Path:
        return self.root / "books"

    @property
    def logs_dir(self) -> Path:
        return self.root / "logs"

    @property
    def progress_path(self) -> Path:
        return self.root / "progress.json"

    @property
    def log_path(self) -> Path:
        return self.logs_dir / "pipeline.log"

    def translation_path(self, slug: str, chapter: int) -> Path:
        return self.translations_dir / slug / f"{int(chapter)}.json"

    def audit_path(self, slug: str, chapter: int) -> Path:
        return self.audits_dir / slug / f"{int(chapter)}.json"

    def book_dir(self, slug: str) -> Path:
        return self.books_dir / slug

    def updated_by_string(self) -> str:
        if self.updated_by:
            return self.updated_by
        return f"pipeline:pid{os.getpid()}"

    def validate(self) -> None:
        if not self.translator_model or not self.auditor_model:
            raise ConfigError("translator and auditor models must be non-empty")
        if self.translator_model == self.auditor_model:
            raise ConfigError(
                "auditor model must differ from translator model "
                f"(both are {self.translator_model!r})"
            )
        if self.workers < 1:
            raise ConfigError("workers must be >= 1")
        if self.retry_max < 1:
            raise ConfigError("retry-max must be >= 1")
        if self.max_structural_retries < 1:
            raise ConfigError("max_structural_retries must be >= 1")
        if self.timeout <= 0 or self.audit_timeout <= 0:
            raise ConfigError("timeouts must be > 0")
        if self.idle_rounds < 0:
            raise ConfigError("idle-rounds must be >= 0")
        if self.min_interval < 0:
            raise ConfigError("min-interval must be >= 0")
        if self.max_chapters is not None and self.max_chapters < 0:
            raise ConfigError("max-chapters must be >= 0")
        if self.book_filter is not None and not self.book_filter:
            raise ConfigError("--books filter is empty")


# ---------------------------------------------------------------------------
# Generic helpers (time, hashing, atomic IO, locks)
# ---------------------------------------------------------------------------

def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def translation_sha256(translation: dict[str, Any]) -> str:
    canonical = json.dumps(
        translation, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return sha256_text(canonical)


def sanitize_error(text: Any, limit: int = 800) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()[:limit]


def atomic_write_text(path: Path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def atomic_write_json(path: Path, obj: Any) -> None:
    text = json.dumps(obj, ensure_ascii=False, indent=2) + "\n"
    atomic_write_text(path, text)


def load_json_safe(path: Path) -> Optional[dict[str, Any]]:
    path = Path(path)
    if not path.is_file():
        return None
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def load_json_strict(path: Path) -> Optional[dict[str, Any]]:
    path = Path(path)
    if not path.is_file():
        return None
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle, object_pairs_hook=_strict_pairs)
    except (OSError, json.JSONDecodeError, DuplicateKeyError, ValueError) as exc:
        raise ValueError(f"{path}: invalid JSON ({exc})") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path}: top-level JSON is not an object")
    return data


def _strict_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise DuplicateKeyError(f"duplicate key {key!r}")
        obj[key] = value
    return obj


_LOCKS_GUARD = threading.Lock()
_THREAD_LOCKS: dict[str, threading.RLock] = {}
_LOCAL = threading.local()


@contextlib.contextmanager
def locked(lock_path: Path) -> Iterator[None]:
    """In-process RLock + cross-process flock on ``lock_path`` (re-entrant)."""
    key = str(Path(lock_path).resolve())
    with _LOCKS_GUARD:
        rlock = _THREAD_LOCKS.get(key)
        if rlock is None:
            rlock = threading.RLock()
            _THREAD_LOCKS[key] = rlock
    with rlock:
        held = getattr(_LOCAL, "held", None)
        if held is None:
            held = set()
            _LOCAL.held = held
        if key in held:
            yield
            return
        held.add(key)
        Path(lock_path).parent.mkdir(parents=True, exist_ok=True)
        handle = open(lock_path, "a+", encoding="utf-8")
        try:
            if fcntl is not None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            yield
        finally:
            try:
                if fcntl is not None:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            finally:
                handle.close()
                held.discard(key)


def progress_lock_path(cfg: Config) -> Path:
    return cfg.locks_dir / "progress.lock"


def book_lock_path(cfg: Config, slug: str) -> Path:
    return cfg.locks_dir / f"book-{slug}.lock"


def make_logger(cfg: Config) -> logging.Logger:
    cfg.logs_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(f"t189.{cfg.root}.{os.getpid()}.{id(cfg)}")
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s [%(threadName)s] %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%SZ",
    )
    formatter.converter = time.gmtime  # type: ignore[assignment]

    file_handler = logging.FileHandler(cfg.log_path, mode="a", encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    stream_handler = logging.StreamHandler(sys.stderr)
    stream_handler.setLevel(logging.INFO)
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)
    return logger


class ErrorTracker:
    """Thread-safe holder for the most recent chapter error."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last_error: Optional[str] = None

    def record(self, message: str) -> None:
        with self._lock:
            self._last_error = sanitize_error(message)

    def get_error(self) -> Optional[str]:
        with self._lock:
            return self._last_error


# ---------------------------------------------------------------------------
# Source loading / selection / chunking
# ---------------------------------------------------------------------------

def book_meta(book: dict[str, Any]) -> dict[str, Any]:
    return {
        "order": book.get("order"),
        "id": book.get("id"),
        "name": book.get("name"),
        "slug": book.get("slug"),
        "testament": book.get("testament"),
        "language": book.get("language", ""),
    }


def load_source(source_path: Path) -> dict[str, Any]:
    path = Path(source_path)
    if not path.is_file():
        raise PipelineError(f"source file not found: {path}")
    try:
        source = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PipelineError(f"cannot read source JSON {path}: {exc}") from exc
    if not isinstance(source, dict) or not isinstance(source.get("books"), list):
        raise PipelineError("source JSON must be an object with a 'books' list")
    seen_slugs: set[str] = set()
    for book in source["books"]:
        if not isinstance(book, dict):
            raise PipelineError("source book entry is not an object")
        for key in ("id", "name", "slug"):
            if not isinstance(book.get(key), str) or not book.get(key):
                raise PipelineError(f"source book missing valid {key!r}")
        if book["slug"] in seen_slugs:
            raise PipelineError(f"duplicate book slug in source: {book['slug']}")
        seen_slugs.add(book["slug"])
        chapters = book.get("chapters")
        if not isinstance(chapters, list) or not chapters:
            raise PipelineError(f"book {book['slug']} has no chapters list")
        for chapter in chapters:
            if not isinstance(chapter, dict) or not isinstance(chapter.get("chapter"), int):
                raise PipelineError(f"book {book['slug']} has invalid chapter entry")
            verses = chapter.get("verses")
            if not isinstance(verses, list) or not verses:
                raise PipelineError(
                    f"book {book['slug']} chapter {chapter['chapter']} has no verses"
                )
            for verse in verses:
                if not isinstance(verse, dict) or not isinstance(verse.get("verse"), int):
                    raise PipelineError(
                        f"book {book['slug']} chapter {chapter['chapter']} has invalid verse"
                    )
                if not isinstance(verse.get("text"), str):
                    raise PipelineError(
                        f"book {book['slug']} chapter {chapter['chapter']} "
                        f"verse {verse.get('verse')} has non-string text"
                    )
    return source


def select_chapters(
    source: dict[str, Any],
    book_filter: Optional[list[str]],
    chapter_filter: Optional[list[int]],
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    books = list(source["books"])
    if book_filter:
        wanted = [b.strip() for b in book_filter if b.strip()]
        by_slug = {b["slug"].lower(): b for b in books}
        by_id = {b["id"].lower(): b for b in books}
        chosen: list[dict[str, Any]] = []
        seen: set[str] = set()
        for token in wanted:
            key = token.lower()
            book = by_slug.get(key) or by_id.get(key)
            if book is None:
                raise ConfigError(f"unknown book filter: {token!r}")
            if book["slug"] not in seen:
                seen.add(book["slug"])
                chosen.append(book)
        books = chosen
    else:
        chosen = books

    if chapter_filter:
        requested = sorted(set(chapter_filter))
        if not requested:
            raise ConfigError("--chapters filter is empty")
        available: set[int] = set()
        for book in books:
            for ch in book["chapters"]:
                available.add(ch["chapter"])
        missing = [n for n in requested if n not in available]
        if missing:
            raise ConfigError(
                "requested chapter(s) not found in selected books: "
                + ", ".join(str(n) for n in missing)
            )

    result: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for book in books:
        for chapter in book["chapters"]:
            if chapter_filter and chapter["chapter"] not in chapter_filter:
                continue
            result.append((book, chapter))
    return result


def chunk_verses(
    verses: list[dict[str, Any]],
    max_verses: int = MAX_VERSES_PER_CHUNK,
    max_chars: int = MAX_SOURCE_CHARS_PER_CHUNK,
) -> list[list[dict[str, Any]]]:
    """Split verses into chunks, never splitting a verse, preserving order."""
    max_verses = max(1, int(max_verses))
    max_chars = max(1, int(max_chars))
    chunks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    current_chars = 0
    for verse in verses:
        vlen = len(str(verse.get("text", "")))
        if current and (len(current) >= max_verses or current_chars + vlen > max_chars):
            chunks.append(current)
            current = []
            current_chars = 0
        current.append(verse)
        current_chars += vlen
    if current:
        chunks.append(current)
    return chunks


def source_totals(source: dict[str, Any]) -> dict[str, int]:
    chapters = 0
    verses = 0
    for book in source["books"]:
        for chapter in book["chapters"]:
            chapters += 1
            verses += len(chapter["verses"])
    return {"books": len(source["books"]), "chapters": chapters, "verses": verses}


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

TRANSLATION_RULES = """RULES (all are mandatory):
1. Translate directly from the original language ({language}) into formal-equivalence English. Preserve every clause, phrase, and meaning. Do not paraphrase, summarize, expand, explain, or omit anything. Do not add words, clauses, sentences, or verse numbers.
2. Use reverent language consistent with historic Christian doctrine and traditional Christian terminology. Zero blasphemy, irreverence, mockery, or doctrinal distortion. Use standard divine names: "LORD" (all capitals) for the tetragrammaton YHWH; "God" for Elohim and Theos; "Jesus Christ"; "Lord" for Adonai and kyrios where appropriate; "Holy Spirit".
3. Preserve the full content of every verse within its own verse. Where a Psalm superscription is merged into a verse in the source, translate it as part of that same verse. Never move text from one verse to another.
4. Output English verse text only. Never include verse numbers, verse labels, headings, commentary, footnotes, translator notes, explanations, or meta-commentary. Do not begin a verse with its number.
5. Do not use markdown, code fences, braces, brackets around verse numbers, or non-English scripts (no Hebrew, Aramaic, or Greek characters). Do not leave placeholders or model tokens.
6. Use clear, dignified modern formal English; avoid colloquialisms and paraphrastic rewording.
7. Do not address the reader and do not mention these instructions, your role, or the translation process.
8. Return ONLY one valid JSON object mapping each verse number (as a string) to that verse's English text, e.g. {{"1":"...","2":"..."}}. Include every requested verse exactly once, with no extra keys, no markdown fences, and no text before or after the JSON."""

AUDIT_CRITERIA = """AUDIT CRITERIA (evaluate every verse against the original-language source):
(a) Fidelity and accuracy: every clause, phrase, and meaning is preserved; no omitted, added, expanded, or paraphrased content; no added or removed verses or clauses; no mistranslations.
(b) Historic Christian doctrine, reverence, and zero blasphemy: the translation must be doctrinally sound and reverent according to historic Christian orthodoxy; reject blasphemy, irreverence, mockery, or doctrinal distortion.
(c) No meta or commentary: no translator notes, commentary, headings, explanations, verse numbers, markdown, braces, model chatter, or non-English scripts inside the verse text.
(d) Structural completeness: every source verse appears exactly once as a non-empty English string; no extra or missing verse keys; all verse text is present and readable.

BLOCKING RULES:
- verdict may ONLY be "pass" if doctrine_ok, reverence_ok, and completeness_ok are all true, additions_removals is false, there are NO critical or major issues in verse_issues, and there are NO critical or major issues in chapter_issues.
- Use "revise" for fixable problems; use "fail" for unusable output. Any critical or major issue requires verdict "revise" or "fail".
- Minor issues may be recorded with severity "minor" (style or small wording suggestions); minor issues do not by themselves block a pass.
- Be strict: a missing or added clause is major or critical; blasphemy or doctrinal error is critical; a missing or extra verse is critical."""

TRANSLATION_WRAPPER = (
    "You are a careful, expert Bible translator producing formal-equivalence English "
    "directly from the original biblical languages for a historic Christian study edition.\n\n"
    "TRANSLATION TASK\n"
    "- Book: {book_name} ({testament}), chapter {chapter}\n"
    "- Source language: {language}\n"
    "- Verse range for this request: {verse_range}\n\n"
    + TRANSLATION_RULES
    + "\n\nSOURCE VERSES ({language}, JSON object mapping verse number to source text):\n{source_json}\n"
)

REVISION_WRAPPER = (
    "You are a careful, expert Bible translator revising a formal-equivalence English "
    "translation directly from the original biblical languages for a historic Christian study edition.\n\n"
    "TRANSLATION REVISION TASK\n"
    "- Book: {book_name} ({testament}), chapter {chapter}\n"
    "- Source language: {language}\n"
    "- An independent audit found blocking issues in the previous English translation. "
    "Produce a complete, corrected English translation of the ENTIRE chapter that resolves every "
    "issue in the audit report while remaining strictly faithful to the source.\n\n"
    + TRANSLATION_RULES
    + "\n\nSOURCE VERSES ({language}, JSON object mapping verse number to source text):\n{source_json}\n\n"
    "PREVIOUS TRANSLATION (JSON object mapping verse number to English text):\n{previous_json}\n\n"
    "INDEPENDENT AUDITOR REPORT (JSON):\n{audit_json}\n"
)

AUDIT_WRAPPER = (
    "You are an independent, strict cross-model auditor of a Bible translation produced by "
    "another model. You did not produce this translation. Audit it against the original-language "
    "source for a historic Christian study edition.\n\n"
    "AUDIT TASK\n"
    "- Book: {book_name} ({testament}), chapter {chapter}\n"
    "- Source language: {language}\n"
    "- Translator model under review: {translator_model}\n\n"
    + AUDIT_CRITERIA
    + "\n\nREQUIRED OUTPUT: Return ONLY one valid JSON object with exactly these keys and no "
    "markdown fences or commentary:\n"
    '{{"verdict":"pass|revise|fail","doctrine_ok":true,"reverence_ok":true,'
    '"completeness_ok":true,"additions_removals":false,'
    '"verse_issues":[{{"verse":1,"severity":"critical|major|minor","issue":"...","suggested_fix":"..."}}],'
    '"chapter_issues":[],"summary":"..."}}\n'
    "Use empty arrays when there are no issues; use JSON booleans; every verse_issue must give a "
    "verse number, severity, issue, and suggested_fix.\n\n"
    "SOURCE VERSES ({language}, JSON object mapping verse number to source text):\n{source_json}\n\n"
    "TRANSLATION TO AUDIT (JSON object mapping verse number to English text):\n{translation_json}\n"
)


def translation_prompt_hash() -> str:
    return sha256_text(PROMPT_VERSION + "\n" + TRANSLATION_RULES)


def audit_prompt_hash() -> str:
    return sha256_text(PROMPT_VERSION + "\n" + AUDIT_CRITERIA)


def _source_json(verses: list[dict[str, Any]]) -> str:
    return json.dumps(
        {str(v["verse"]): v["text"] for v in verses},
        ensure_ascii=False,
        indent=1,
    )


def _verse_range(verses: list[dict[str, Any]]) -> str:
    if not verses:
        return ""
    first, last = verses[0]["verse"], verses[-1]["verse"]
    return str(first) if first == last else f"{first}-{last}"


def build_translation_prompt(
    book: dict[str, Any], chapter_obj: dict[str, Any], chunk: list[dict[str, Any]]
) -> str:
    return TRANSLATION_WRAPPER.format(
        book_name=book["name"],
        testament=book.get("testament", ""),
        chapter=chapter_obj["chapter"],
        language=book.get("language") or "the original language",
        verse_range=_verse_range(chunk),
        source_json=_source_json(chunk),
    )


def build_revision_prompt(
    book: dict[str, Any],
    chapter_obj: dict[str, Any],
    previous_translation: dict[str, Any],
    audit: dict[str, Any],
) -> str:
    return REVISION_WRAPPER.format(
        book_name=book["name"],
        testament=book.get("testament", ""),
        chapter=chapter_obj["chapter"],
        language=book.get("language") or "the original language",
        source_json=_source_json(chapter_obj["verses"]),
        previous_json=json.dumps(previous_translation, ensure_ascii=False, indent=1),
        audit_json=json.dumps(audit, ensure_ascii=False, indent=1),
    )


def build_audit_prompt(
    book: dict[str, Any],
    chapter_obj: dict[str, Any],
    translation: dict[str, Any],
    translator_model: str,
) -> str:
    return AUDIT_WRAPPER.format(
        book_name=book["name"],
        testament=book.get("testament", ""),
        chapter=chapter_obj["chapter"],
        language=book.get("language") or "the original language",
        translator_model=translator_model,
        source_json=_source_json(chapter_obj["verses"]),
        translation_json=json.dumps(translation, ensure_ascii=False, indent=1),
    )


# ---------------------------------------------------------------------------
# Model output parsing / structural validation
# ---------------------------------------------------------------------------

def parse_translation_text(text: str) -> dict[str, Any]:
    obj = extract_json_object(text)
    return obj


def _coerce_bool(value: Any, name: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered == "true":
            return True
        if lowered == "false":
            return False
    raise ParseError(f"audit field {name!r} is not a boolean")


def parse_audit_text(text: str) -> dict[str, Any]:
    raw = extract_json_object(text)
    if "verdict" not in raw:
        raise ParseError("audit JSON missing 'verdict'")
    verdict = str(raw.get("verdict", "")).strip().lower()
    if verdict not in ("pass", "revise", "fail"):
        raise ParseError(f"audit verdict invalid: {raw.get('verdict')!r}")

    normalized: dict[str, Any] = {"verdict": verdict}
    for key in ("doctrine_ok", "reverence_ok", "completeness_ok", "additions_removals"):
        if key not in raw:
            raise ParseError(f"audit JSON missing {key!r}")
        normalized[key] = _coerce_bool(raw[key], key)

    verse_issues_raw = raw.get("verse_issues", [])
    if verse_issues_raw is None:
        verse_issues_raw = []
    if not isinstance(verse_issues_raw, list):
        raise ParseError("audit field 'verse_issues' must be a list")
    verse_issues: list[dict[str, Any]] = []
    for item in verse_issues_raw:
        if isinstance(item, dict):
            issue = dict(item)
            severity = str(issue.get("severity", "major")).strip().lower()
            if severity not in ("critical", "major", "minor"):
                severity = "major"
            issue["severity"] = severity
            verse_issues.append(issue)
        elif isinstance(item, str) and item.strip():
            verse_issues.append(
                {"verse": None, "severity": "major", "issue": item.strip(), "suggested_fix": ""}
            )
    chapter_issues_raw = raw.get("chapter_issues", [])
    if chapter_issues_raw is None:
        chapter_issues_raw = []
    if not isinstance(chapter_issues_raw, list):
        raise ParseError("audit field 'chapter_issues' must be a list")
    chapter_issues = []
    for item in chapter_issues_raw:
        if isinstance(item, dict):
            issue = dict(item)
            if "severity" in issue:
                severity = str(issue.get("severity")).strip().lower()
                issue["severity"] = (
                    severity if severity in ("critical", "major", "minor") else "major"
                )
            chapter_issues.append(issue)
        else:
            chapter_issues.append(item)
    summary = raw.get("summary", "")
    normalized["verse_issues"] = verse_issues
    normalized["chapter_issues"] = chapter_issues
    normalized["summary"] = str(summary) if not isinstance(summary, str) else summary
    return normalized


def is_audit_passing(audit: Any) -> bool:
    """Apply blocking criteria to a normalized audit or audit state object."""
    if not isinstance(audit, dict):
        return False
    if str(audit.get("verdict", "")).strip().lower() != "pass":
        return False
    flags = audit.get("flags") if isinstance(audit.get("flags"), dict) else audit
    if flags.get("doctrine_ok") is not True:
        return False
    if flags.get("reverence_ok") is not True:
        return False
    if flags.get("completeness_ok") is not True:
        return False
    if flags.get("additions_removals") is not False:
        return False
    issues = audit.get("issues") if isinstance(audit.get("issues"), dict) else audit
    verse_issues = issues.get("verse_issues", audit.get("verse_issues", []))
    chapter_issues = issues.get("chapter_issues", audit.get("chapter_issues", []))
    if verse_issues is None:
        verse_issues = []
    if chapter_issues is None:
        chapter_issues = []
    if not isinstance(verse_issues, list) or not isinstance(chapter_issues, list):
        return False
    for issue in verse_issues:
        if isinstance(issue, dict):
            severity = str(issue.get("severity", "major")).strip().lower()
            if severity != "minor":
                return False
        elif issue:
            return False
    for issue in chapter_issues:
        if isinstance(issue, dict):
            severity = str(issue.get("severity", "major")).strip().lower()
            if severity != "minor":
                return False
        elif issue:
            return False
    return True


def summarize_audit(audit: Any) -> str:
    if not isinstance(audit, dict):
        return "no audit details"
    flags = audit.get("flags") if isinstance(audit.get("flags"), dict) else audit
    issues = audit.get("issues") if isinstance(audit.get("issues"), dict) else audit
    parts: list[str] = []
    verdict = audit.get("verdict")
    if verdict is not None:
        parts.append(f"verdict={verdict}")
    bad_flags = [k for k in ("doctrine_ok", "reverence_ok", "completeness_ok") if flags.get(k) is not True]
    if flags.get("additions_removals") is not False:
        bad_flags.append("additions_removals")
    if bad_flags:
        parts.append("bad_flags=" + ",".join(bad_flags))
    verse_issues = issues.get("verse_issues", audit.get("verse_issues", [])) or []
    for issue in verse_issues[:5]:
        if isinstance(issue, dict):
            parts.append(
                f"v{issue.get('verse')}:{issue.get('severity')}: {sanitize_error(issue.get('issue'), 160)}"
            )
    chapter_issues = issues.get("chapter_issues", audit.get("chapter_issues", [])) or []
    for issue in chapter_issues[:3]:
        if isinstance(issue, dict):
            parts.append(f"chapter:{issue.get('severity')}: {sanitize_error(issue.get('issue'), 160)}")
        else:
            parts.append(f"chapter: {sanitize_error(issue, 160)}")
    summary = audit.get("summary")
    if summary:
        parts.append(f"summary={sanitize_error(summary, 200)}")
    return "; ".join(parts) if parts else "audit blocked"


SOURCE_SCRIPT_RE = re.compile(
    r"[\u0370-\u03FF\u1F00-\u1FFF\u0590-\u05FF\uFB1D-\uFB4F]"
)

META_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("code_fence", re.compile(r"```|~~~")),
    ("markdown_emphasis", re.compile(r"\*\*|__")),
    ("markdown_heading", re.compile(r"(?:^|\s)#{1,6}\s")),
    ("brace", re.compile(r"[{}]")),
    ("backtick", re.compile(r"`")),
    ("translation_label", re.compile(r"(?i)\btranslation\s*:")),
    ("note_label", re.compile(r"(?i)(?:^|\s)(?:translator(?:'s)?\s+)?note\s*:")),
    ("commentary_label", re.compile(r"(?i)\bcommentary\s*:")),
    ("chatter_here", re.compile(r"(?i)^\s*(?:here is|here are|below is|below are)\b")),
    ("chatter_ai", re.compile(r"(?i)\b(?:as an ai|ai language model|language model|i am an ai|i'm an ai)\b")),
    ("chatter_refusal", re.compile(r"(?i)^\s*(?:i'm sorry|i am sorry|i cannot|i can't|sure[,!]|certainly[,!])")),
    ("translator_note", re.compile(r"(?i)\btranslator(?:'s)?\s+note\b")),
    ("model_token", re.compile(r"<\|.*?\|>|</?think>|\[/?INST\]|\[/?SYS\]")),
    ("meta_verse_label", re.compile(r"(?i)^\s*verse\s+\d+\s*[:)-]\s+\S")),
]


def validate_verse_text(raw: Any, verse_num: int) -> tuple[str, list[str]]:
    """Normalize and validate a single English verse string."""
    if not isinstance(raw, str):
        return "", [f"verse {verse_num}: value is not a string"]
    normalized = normalize_whitespace(raw)
    errors: list[str] = []
    if not normalized:
        return normalized, [f"verse {verse_num}: empty text"]
    if SOURCE_SCRIPT_RE.search(normalized):
        errors.append(f"verse {verse_num}: contains source-language (Hebrew/Aramaic/Greek) characters")
    for name, pattern in META_PATTERNS:
        if pattern.search(normalized):
            errors.append(f"verse {verse_num}: contains meta/markup pattern ({name})")
    # Leading verse numbers (e.g. "1 In the beginning", "1. In", "[1] In").
    if re.match(r"^\s*\[\d{1,3}\]\s+", normalized):
        errors.append(f"verse {verse_num}: leading verse number")
    elif re.match(r"^\s*\d{1,3}\s*[.:)]\s+", normalized):
        errors.append(f"verse {verse_num}: leading verse number")
    else:
        m = re.match(r"^\s*(\d{1,3})\s+", normalized)
        if m and int(m.group(1)) <= 200:
            errors.append(f"verse {verse_num}: leading verse number")
    if "\ufffd" in normalized:
        errors.append(f"verse {verse_num}: contains Unicode replacement character")
    if not re.search(r"[A-Za-z]", normalized):
        errors.append(f"verse {verse_num}: contains no English letters")
    if len(normalized) > MAX_VERSE_CHARS:
        errors.append(f"verse {verse_num}: unreasonably long ({len(normalized)} chars)")
    return normalized, errors


def validate_translation(
    translation: Any,
    verses: list[dict[str, Any]],
    context: str = "translation",
) -> tuple[list[str], dict[str, str]]:
    """Validate verse key set + verse text; return (errors, normalized dict)."""
    if not isinstance(translation, dict):
        return [f"{context}: output is not a JSON object"], {}
    expected: dict[str, dict[str, Any]] = {str(v["verse"]): v for v in verses}
    errors: list[str] = []
    # Source verse numbers must be unique and contiguous.
    source_nums = [v["verse"] for v in verses]
    if len(set(source_nums)) != len(source_nums):
        errors.append(f"{context}: source verses contain duplicates")
    if source_nums and source_nums != list(range(source_nums[0], source_nums[0] + len(source_nums))):
        errors.append(f"{context}: source verse numbers are not contiguous")
    if len(expected) != len(verses):
        errors.append(f"{context}: source verse keys collide")

    got_keys = set(translation.keys())
    all_string_keys = all(isinstance(k, str) for k in translation.keys())
    if not all_string_keys:
        errors.append(f"{context}: non-string verse key present")
    expected_keys = set(expected.keys())
    missing = sorted(expected_keys - got_keys, key=lambda k: (len(k), k))
    extra = sorted(got_keys - expected_keys, key=lambda k: (len(str(k)), str(k)))
    if missing:
        errors.append(f"{context}: missing verse(s) {', '.join(missing)}")
    if extra:
        errors.append(f"{context}: extra verse(s) {', '.join(map(str, extra))}")
    # Canonical integer-string keys only (reject "01", "1.0", etc.).
    for key in sorted(expected_keys & got_keys, key=lambda k: int(k)):
        if key != str(int(key)):
            errors.append(f"{context}: non-canonical verse key {key!r}")

    normalized: dict[str, str] = {}
    for key in sorted(expected_keys & got_keys, key=lambda k: int(k)):
        text, verse_errors = validate_verse_text(translation[key], int(key))
        if verse_errors:
            errors.extend(f"{context}: {e}" for e in verse_errors)
        else:
            normalized[key] = text
    return errors, normalized


# ---------------------------------------------------------------------------
# Translation / audit state
# ---------------------------------------------------------------------------

def build_chunk_metadata(
    chunks: list[list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    meta: list[dict[str, Any]] = []
    for index, chunk in enumerate(chunks):
        meta.append(
            {
                "index": index,
                "verses": [v["verse"] for v in chunk],
                "verse_count": len(chunk),
                "source_chars": sum(len(str(v["text"])) for v in chunk),
            }
        )
    return meta


def split_translation_into_chunks(
    translation: dict[str, str], chunks: list[list[dict[str, Any]]]
) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for index, chunk in enumerate(chunks):
        result.append(
            {
                "index": index,
                "translation": {str(v["verse"]): translation[str(v["verse"])] for v in chunk},
            }
        )
    return result


def build_translation_state(
    cfg: Config,
    book: dict[str, Any],
    chapter_obj: dict[str, Any],
    chunks: list[list[dict[str, Any]]],
    translation: dict[str, str],
    chunk_translations: list[dict[str, str]],
    model: str,
) -> dict[str, Any]:
    now = utc_now()
    meta = build_chunk_metadata(chunks)
    return {
        "schema_version": SCHEMA_VERSION,
        "task": TASK_ID,
        "book": book_meta(book),
        "chapter": chapter_obj["chapter"],
        "chunks": meta,
        "chunk_translations": [
            {"index": i, "translation": dict(ct)} for i, ct in enumerate(chunk_translations)
        ],
        "translation": dict(translation),
        "model": model,
        "translator_model": model,
        "prompt_version": PROMPT_VERSION,
        "prompt_hash": translation_prompt_hash(),
        "created_at": now,
        "updated_at": now,
        "revision": 0,
        "history": [
            {
                "revision": 0,
                "mode": "initial",
                "translation_sha256": translation_sha256(translation),
                "model": model,
                "created_at": now,
            }
        ],
        "last_error": None,
    }


def build_revision_state(
    cfg: Config,
    book: dict[str, Any],
    chapter_obj: dict[str, Any],
    previous_state: dict[str, Any],
    new_translation: dict[str, str],
    model: str,
) -> dict[str, Any]:
    now = utc_now()
    chunks_meta = previous_state.get("chunks")
    # Recompute chunk boundaries deterministically if prior state lacked them.
    source_verses = chapter_obj["verses"]
    verse_by_num = {v["verse"]: v for v in source_verses}
    chunks: list[list[dict[str, Any]]] = []
    if isinstance(chunks_meta, list) and chunks_meta:
        valid = True
        for cm in chunks_meta:
            if not isinstance(cm, dict) or not isinstance(cm.get("verses"), list):
                valid = False
                break
            chunk_verses = []
            for num in cm["verses"]:
                if num not in verse_by_num:
                    valid = False
                    break
                chunk_verses.append(verse_by_num[num])
            if not valid:
                break
            chunks.append(chunk_verses)
        if valid:
            flattened = [v["verse"] for chunk in chunks for v in chunk]
            if flattened != [v["verse"] for v in source_verses]:
                valid = False
        if not valid:
            chunks = []
    if not chunks:
        chunks = chunk_verses(source_verses)
    revision = int(previous_state.get("revision", 0) or 0) + 1
    history = list(previous_state.get("history") or [])
    history.append(
        {
            "revision": revision,
            "mode": "revision",
            "translation_sha256": translation_sha256(new_translation),
            "model": model,
            "updated_at": now,
        }
    )
    state = dict(previous_state)
    state.update(
        {
            "schema_version": SCHEMA_VERSION,
            "task": TASK_ID,
            "book": book_meta(book),
            "chapter": chapter_obj["chapter"],
            "chunks": build_chunk_metadata(chunks),
            "chunk_translations": split_translation_into_chunks(new_translation, chunks),
            "translation": dict(new_translation),
            "model": model,
            "translator_model": model,
            "prompt_version": PROMPT_VERSION,
            "prompt_hash": translation_prompt_hash(),
            "updated_at": now,
            "revision": revision,
            "history": history,
            "last_error": None,
        }
    )
    return state


def build_audit_state(
    book: dict[str, Any],
    chapter_obj: dict[str, Any],
    auditor_model: str,
    translator_model: str,
    sha: str,
    audit: dict[str, Any],
    translation_revision: int,
    existing: Optional[dict[str, Any]],
) -> dict[str, Any]:
    now = utc_now()
    attempts: list[dict[str, Any]] = []
    if isinstance(existing, dict) and isinstance(existing.get("attempts"), list):
        attempts = [a for a in existing["attempts"] if isinstance(a, dict)]
    passing = is_audit_passing(audit)
    flags = {
        "doctrine_ok": bool(audit.get("doctrine_ok")),
        "reverence_ok": bool(audit.get("reverence_ok")),
        "completeness_ok": bool(audit.get("completeness_ok")),
        "additions_removals": bool(audit.get("additions_removals")),
    }
    issues = {
        "verse_issues": audit.get("verse_issues", []),
        "chapter_issues": audit.get("chapter_issues", []),
    }
    attempts.append(
        {
            "attempt": len(attempts) + 1,
            "translation_revision": int(translation_revision),
            "translation_sha256": sha,
            "translator_model": translator_model,
            "auditor_model": auditor_model,
            "audited_at": now,
            "verdict": audit.get("verdict"),
            "flags": flags,
            "issues": issues,
            "summary": audit.get("summary", ""),
            "passing": passing,
            "blocking": not passing,
            "raw_audit": audit,
        }
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "task": TASK_ID,
        "book": book_meta(book),
        "chapter": chapter_obj["chapter"],
        "translator_model": translator_model,
        "auditor_model": auditor_model,
        "translation_sha256": sha,
        "verdict": audit.get("verdict"),
        "flags": flags,
        "issues": issues,
        "summary": audit.get("summary", ""),
        "raw_audit": audit,
        "attempts": attempts,
        "revision_cycles": int(translation_revision),
        "audited_at": now,
        "updated_at": now,
        "prompt_version": PROMPT_VERSION,
        "prompt_hash": audit_prompt_hash(),
        "last_error": None,
    }


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------

@dataclass
class VerifyResult:
    verified: bool
    reason: str = ""
    translation: Optional[dict[str, Any]] = None
    normalized_translation: Optional[dict[str, str]] = None
    tstate: Optional[dict[str, Any]] = None
    astate: Optional[dict[str, Any]] = None


def verify_chapter_state(
    cfg: Config,
    book: dict[str, Any],
    chapter_obj: dict[str, Any],
    tstate: Optional[dict[str, Any]] = None,
    astate: Optional[dict[str, Any]] = None,
    load_states: bool = True,
) -> VerifyResult:
    """A chapter is verified only if state, structure, hash, audit, models agree."""
    slug = book["slug"]
    chapter_num = int(chapter_obj["chapter"])
    if tstate is None and load_states:
        tstate = load_json_safe(cfg.translation_path(slug, chapter_num))
    if astate is None and load_states:
        astate = load_json_safe(cfg.audit_path(slug, chapter_num))
    if not isinstance(tstate, dict):
        return VerifyResult(False, "translation state missing")
    if not isinstance(tstate.get("translation"), dict):
        return VerifyResult(False, "translation missing from translation state", tstate=tstate)
    if tstate.get("chapter") is not None and int(tstate["chapter"]) != chapter_num:
        return VerifyResult(False, "translation state chapter mismatch", tstate=tstate)
    tbook = tstate.get("book") if isinstance(tstate.get("book"), dict) else {}
    if tbook.get("slug") not in (None, slug):
        return VerifyResult(False, "translation state book mismatch", tstate=tstate)

    translation = tstate["translation"]
    errors, normalized = validate_translation(
        translation, chapter_obj["verses"], context=f"{slug} {chapter_num}"
    )
    if errors:
        return VerifyResult(
            False,
            "translation structural validation failed: " + "; ".join(errors[:4]),
            translation=translation,
            normalized_translation=normalized,
            tstate=tstate,
            astate=astate,
        )
    translator_model = tstate.get("translator_model") or tstate.get("model")
    if not isinstance(translator_model, str) or not translator_model:
        return VerifyResult(False, "translation model missing", tstate=tstate, astate=astate)
    if not isinstance(astate, dict):
        return VerifyResult(
            False,
            "audit state missing",
            translation=translation,
            normalized_translation=normalized,
            tstate=tstate,
        )
    if astate.get("chapter") is not None and int(astate["chapter"]) != chapter_num:
        return VerifyResult(False, "audit state chapter mismatch", tstate=tstate, astate=astate)
    abook = astate.get("book") if isinstance(astate.get("book"), dict) else {}
    if abook.get("slug") not in (None, slug):
        return VerifyResult(False, "audit state book mismatch", tstate=tstate, astate=astate)
    if astate.get("translator_model") != translator_model:
        return VerifyResult(False, "audit translator_model does not match translation model",
                            tstate=tstate, astate=astate)
    auditor_model = astate.get("auditor_model")
    if not isinstance(auditor_model, str) or not auditor_model:
        return VerifyResult(False, "auditor_model missing in audit state",
                            tstate=tstate, astate=astate)
    if auditor_model == translator_model:
        return VerifyResult(False, "auditor_model must differ from translator_model",
                            tstate=tstate, astate=astate)
    expected_sha = translation_sha256(translation)
    if astate.get("translation_sha256") != expected_sha:
        return VerifyResult(False, "translation_sha256 mismatch (stale audit)",
                            tstate=tstate, astate=astate)
    if not is_audit_passing(astate):
        return VerifyResult(
            False,
            "audit not passing: " + summarize_audit(astate),
            translation=translation,
            normalized_translation=normalized,
            tstate=tstate,
            astate=astate,
        )
    return VerifyResult(
        True,
        "",
        translation=translation,
        normalized_translation=normalized,
        tstate=tstate,
        astate=astate,
    )


# ---------------------------------------------------------------------------
# Materialization: chapter markdown, book.json
# ---------------------------------------------------------------------------

def render_chapter_md(
    book: dict[str, Any], chapter_num: int, verses: list[dict[str, Any]]
) -> str:
    lines = [f"# {book['name']} {chapter_num}", ""]
    for verse in verses:
        lines.append(f"**{verse['verse']}** {normalize_whitespace(verse['text'])}")
    return "\n".join(lines) + "\n"


def _render_from_result(
    book: dict[str, Any], chapter_obj: dict[str, Any], result: VerifyResult
) -> str:
    normalized = result.normalized_translation or {}
    verses = [
        {"verse": v["verse"], "text": normalized[str(v["verse"])]}
        for v in chapter_obj["verses"]
    ]
    return render_chapter_md(book, int(chapter_obj["chapter"]), verses)


def _scan_book_verified(
    cfg: Config, book: dict[str, Any]
) -> dict[int, VerifyResult]:
    results: dict[int, VerifyResult] = {}
    for chapter_obj in book["chapters"]:
        results[int(chapter_obj["chapter"])] = verify_chapter_state(cfg, book, chapter_obj)
    return results


def build_book_json(
    book: dict[str, Any], results: dict[int, VerifyResult], updated_at: Optional[str] = None
) -> tuple[dict[str, Any], int]:
    now = updated_at or utc_now()
    chapters_out: list[dict[str, Any]] = []
    verified_verses = 0
    for chapter_obj in sorted(book["chapters"], key=lambda c: int(c["chapter"])):
        ch_num = int(chapter_obj["chapter"])
        res = results.get(ch_num)
        if not res or not res.verified:
            continue
        normalized = res.normalized_translation or {}
        verses = [
            {"verse": v["verse"], "text": normalized[str(v["verse"])]}
            for v in chapter_obj["verses"]
        ]
        verified_verses += len(verses)
        tstate = res.tstate or {}
        astate = res.astate or {}
        chapters_out.append(
            {
                "chapter": ch_num,
                "verse_count": len(verses),
                "verified": True,
                "translator_model": tstate.get("translator_model") or tstate.get("model"),
                "auditor_model": astate.get("auditor_model"),
                "verified_at": astate.get("audited_at") or astate.get("updated_at") or now,
                "markdown": f"{ch_num}.md",
                "verses": verses,
            }
        )
    chapter_count = len(book["chapters"])
    verse_count = sum(len(c["verses"]) for c in book["chapters"])
    verified_chapters = len(chapters_out)
    meta = book_meta(book)
    obj = {
        "schema_version": SCHEMA_VERSION,
        "task": TASK_ID,
        **meta,
        "book_verified": bool(chapter_count > 0 and verified_chapters == chapter_count),
        "chapter_count": chapter_count,
        "verse_count": verse_count,
        "verified_chapters": verified_chapters,
        "verified_verses": verified_verses,
        "updated_at": now,
        "chapters": chapters_out,
    }
    return obj, verified_chapters


def _apply_chapter_md_updates_locked(
    cfg: Config,
    book: dict[str, Any],
    chapter_md_updates: dict[int, Optional[str]],
    results: Optional[dict[int, VerifyResult]] = None,
) -> dict[str, Any]:
    book_dir = cfg.book_dir(book["slug"])
    for ch_num, content in chapter_md_updates.items():
        md_path = book_dir / f"{int(ch_num)}.md"
        if content is None:
            if md_path.exists():
                md_path.unlink()
        else:
            atomic_write_text(md_path, content)
    if results is None:
        results = _scan_book_verified(cfg, book)
    obj, verified_chapters = build_book_json(book, results)
    book_json_path = book_dir / "book.json"
    if verified_chapters > 0:
        atomic_write_json(book_json_path, obj)
    elif book_json_path.exists():
        book_json_path.unlink()
    return obj


def materialize_verified_chapter(
    cfg: Config,
    book: dict[str, Any],
    chapter_obj: dict[str, Any],
    normalized_translation: dict[str, str],
) -> dict[str, Any]:
    ch_num = int(chapter_obj["chapter"])
    verses = [
        {"verse": v["verse"], "text": normalized_translation[str(v["verse"])]}
        for v in chapter_obj["verses"]
    ]
    md = render_chapter_md(book, ch_num, verses)
    with locked(book_lock_path(cfg, book["slug"])):
        return _apply_chapter_md_updates_locked(cfg, book, {ch_num: md})


def drop_chapter_output(cfg: Config, book: dict[str, Any], chapter_num: int) -> None:
    with locked(book_lock_path(cfg, book["slug"])):
        _apply_chapter_md_updates_locked(cfg, book, {int(chapter_num): None})


def materialize_book(cfg: Config, book: dict[str, Any]) -> dict[str, Any]:
    """Full re-materialization of a book from verified state (no model calls)."""
    with locked(book_lock_path(cfg, book["slug"])):
        results = _scan_book_verified(cfg, book)
        updates: dict[int, Optional[str]] = {}
        for chapter_obj in book["chapters"]:
            ch_num = int(chapter_obj["chapter"])
            res = results[ch_num]
            if res.verified:
                updates[ch_num] = _render_from_result(book, chapter_obj, res)
            else:
                updates[ch_num] = None
        return _apply_chapter_md_updates_locked(cfg, book, updates, results=results)


# ---------------------------------------------------------------------------
# Progress tracking
# ---------------------------------------------------------------------------

def compute_book_progress(
    cfg: Config, book: dict[str, Any]
) -> tuple[dict[str, Any], bool, list[dict[str, Any]]]:
    """Return (book_progress entry, any_attempted_unverified, failures)."""
    chapters_total = len(book["chapters"])
    verses_total = sum(len(c["verses"]) for c in book["chapters"])
    verified_chapters = 0
    verified_verses = 0
    attempted_unverified = False
    failures: list[dict[str, Any]] = []
    slug = book["slug"]
    for chapter_obj in book["chapters"]:
        ch_num = int(chapter_obj["chapter"])
        res = verify_chapter_state(cfg, book, chapter_obj)
        if res.verified:
            verified_chapters += 1
            verified_verses += len(chapter_obj["verses"])
            continue
        tpath = cfg.translation_path(slug, ch_num)
        apath = cfg.audit_path(slug, ch_num)
        attempted = tpath.exists() or apath.exists()
        if attempted:
            attempted_unverified = True
        last_error = None
        for state in (res.astate, res.tstate):
            if isinstance(state, dict) and state.get("last_error"):
                last_error = sanitize_error(state["last_error"])
        if attempted or last_error:
            failures.append(
                {
                    "slug": slug,
                    "book": book.get("name"),
                    "chapter": ch_num,
                    "reason": sanitize_error(res.reason, 400),
                    "last_error": last_error,
                }
            )
    entry = {
        "slug": slug,
        "name": book.get("name"),
        "chapters_total": chapters_total,
        "chapters_verified": verified_chapters,
        "verses_total": verses_total,
        "verses_verified": verified_verses,
        "verified": bool(chapters_total > 0 and verified_chapters == chapters_total),
    }
    return entry, attempted_unverified, failures


def _compute_progress_data(
    cfg: Config,
    source: dict[str, Any],
    *,
    final: bool,
    runtime_error: Optional[str] = None,
    models: Optional[dict[str, str]] = None,
    updated_by: Optional[str] = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    book_progress: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    any_attempted = False
    for book in source["books"]:
        entry, attempted, book_failures = compute_book_progress(cfg, book)
        book_progress.append(entry)
        any_attempted = any_attempted or attempted
        failures.extend(book_failures)
    st = source_totals(source)
    books_verified = sum(1 for b in book_progress if b["verified"])
    chapters_verified = sum(b["chapters_verified"] for b in book_progress)
    verses_verified = sum(b["verses_verified"] for b in book_progress)
    totals = {
        "books": st["books"],
        "books_verified": books_verified,
        "chapters": st["chapters"],
        "chapters_verified": chapters_verified,
        "verses": st["verses"],
        "verses_verified": verses_verified,
    }
    all_verified = st["chapters"] > 0 and chapters_verified == st["chapters"]
    if all_verified:
        status = "complete"
        last_error = None
    elif final:
        if any_attempted or runtime_error or failures:
            status = "incomplete_errors"
        elif chapters_verified > 0:
            status = "in_progress"
        else:
            status = "not_started"
        last_error = runtime_error or _latest_failure_error(failures)
    else:
        status = "in_progress" if (chapters_verified > 0 or any_attempted) else "not_started"
        last_error = runtime_error or _latest_failure_error(failures)
    snapshot = {
        "schema_version": SCHEMA_VERSION,
        "task": TASK_ID,
        "updated_at": utc_now(),
        "status": status,
        "totals": totals,
        "models": models or {
            "translator": cfg.translator_model,
            "auditor": cfg.auditor_model,
        },
        "book_progress": book_progress,
        "last_error": last_error,
        "updated_by": updated_by or cfg.updated_by_string(),
    }
    return snapshot, failures


def _latest_failure_error(failures: list[dict[str, Any]]) -> Optional[str]:
    for failure in reversed(failures):
        if failure.get("last_error"):
            return failure["last_error"]
        if failure.get("reason"):
            return failure["reason"]
    return None


def compute_progress_snapshot(
    cfg: Config,
    source: dict[str, Any],
    *,
    final: bool = True,
    runtime_error: Optional[str] = None,
    models: Optional[dict[str, str]] = None,
) -> dict[str, Any]:
    snapshot, _ = _compute_progress_data(
        cfg, source, final=final, runtime_error=runtime_error, models=models
    )
    return snapshot


def write_progress_snapshot(cfg: Config, snapshot: dict[str, Any]) -> None:
    with locked(progress_lock_path(cfg)):
        atomic_write_json(cfg.progress_path, snapshot)


def rebuild_progress(
    cfg: Config,
    source: dict[str, Any],
    *,
    final: bool = False,
    runtime_error: Optional[str] = None,
    models: Optional[dict[str, str]] = None,
) -> dict[str, Any]:
    with locked(progress_lock_path(cfg)):
        snapshot, _ = _compute_progress_data(
            cfg, source, final=final, runtime_error=runtime_error, models=models
        )
        atomic_write_json(cfg.progress_path, snapshot)
    return snapshot


def update_progress_for_book(
    cfg: Config,
    source: dict[str, Any],
    book: dict[str, Any],
    runtime_error: Optional[str] = None,
) -> dict[str, Any]:
    """Update progress.json incrementally for one book under a cross-process lock."""
    with locked(progress_lock_path(cfg)):
        existing = load_json_safe(cfg.progress_path)
        st = source_totals(source)
        reuse = False
        if isinstance(existing, dict) and existing.get("task") == TASK_ID:
            old_totals = existing.get("totals") if isinstance(existing.get("totals"), dict) else {}
            if (
                old_totals.get("books") == st["books"]
                and old_totals.get("chapters") == st["chapters"]
                and old_totals.get("verses") == st["verses"]
                and isinstance(existing.get("book_progress"), list)
                and len(existing["book_progress"]) == len(source["books"])
            ):
                reuse = True
        if not reuse:
            snapshot, _ = _compute_progress_data(
                cfg, source, final=False, runtime_error=runtime_error
            )
            atomic_write_json(cfg.progress_path, snapshot)
            return snapshot

        entry, _attempted, failures = compute_book_progress(cfg, book)
        entries: list[dict[str, Any]] = []
        replaced = False
        for old in existing["book_progress"]:
            if isinstance(old, dict) and old.get("slug") == book["slug"]:
                entries.append(entry)
                replaced = True
            elif isinstance(old, dict):
                entries.append(old)
        if not replaced:
            entries.append(entry)
            entries.sort(key=lambda e: next(
                (b.get("order", 0) for b in source["books"] if b["slug"] == e.get("slug")), 0
            ))
        books_verified = sum(1 for b in entries if b.get("verified") is True)
        chapters_verified = sum(int(b.get("chapters_verified", 0)) for b in entries)
        verses_verified = sum(int(b.get("verses_verified", 0)) for b in entries)
        totals = {
            "books": st["books"],
            "books_verified": books_verified,
            "chapters": st["chapters"],
            "chapters_verified": chapters_verified,
            "verses": st["verses"],
            "verses_verified": verses_verified,
        }
        all_verified = st["chapters"] > 0 and chapters_verified == st["chapters"]
        prior_error = existing.get("last_error")
        if all_verified:
            status = "complete"
            last_error = None
        else:
            status = "in_progress"
            last_error = runtime_error or prior_error
        models = existing.get("models") if isinstance(existing.get("models"), dict) else {
            "translator": cfg.translator_model,
            "auditor": cfg.auditor_model,
        }
        snapshot = {
            "schema_version": SCHEMA_VERSION,
            "task": TASK_ID,
            "updated_at": utc_now(),
            "status": status,
            "totals": totals,
            "models": models,
            "book_progress": entries,
            "last_error": last_error,
            "updated_by": cfg.updated_by_string(),
        }
        atomic_write_json(cfg.progress_path, snapshot)
        return snapshot


# ---------------------------------------------------------------------------
# Translation / revision / audit execution
# ---------------------------------------------------------------------------

def _call_with_retries(
    cfg: Config,
    limiter: RateLimiter,
    logger: logging.Logger,
    *,
    model: str,
    prompt: str,
    timeout: float,
    action: str,
    book: dict[str, Any],
    chapter: Any,
    parse_fn: Callable[[str], Any],
) -> Any:
    return call_model(
        model=model,
        prompt=prompt,
        timeout=timeout,
        retry_max=cfg.retry_max,
        limiter=limiter,
        sandbox_dir=cfg.sandbox_dir,
        logger=logger,
        action=action,
        book=book["slug"],
        chapter=chapter,
        parse_fn=parse_fn,
        runner=cfg.runner,
        cooldown_base=cfg.cooldown_base,
        cooldown_max=cfg.cooldown_max,
        sleep_fn=cfg.sleep_fn,
    )


def translate_fresh(
    cfg: Config,
    limiter: RateLimiter,
    logger: logging.Logger,
    book: dict[str, Any],
    chapter_obj: dict[str, Any],
) -> tuple[dict[str, str], list[list[dict[str, Any]]], list[dict[str, str]]]:
    chapter_num = int(chapter_obj["chapter"])
    verses = chapter_obj["verses"]
    chunks = chunk_verses(verses, MAX_VERSES_PER_CHUNK, MAX_SOURCE_CHARS_PER_CHUNK)
    chunk_translations: list[dict[str, str]] = []
    for chunk_index, chunk in enumerate(chunks):
        prompt = build_translation_prompt(book, chapter_obj, chunk)
        accepted: Optional[dict[str, str]] = None
        last_errors: list[str] = []
        for structural_attempt in range(1, cfg.max_structural_retries + 1):
            raw = _call_with_retries(
                cfg,
                limiter,
                logger,
                model=cfg.translator_model,
                prompt=prompt,
                timeout=cfg.timeout,
                action="translate",
                book=book,
                chapter=chapter_num,
                parse_fn=parse_translation_text,
            )
            errors, normalized = validate_translation(
                raw, chunk, context=f"chunk {chunk_index + 1}"
            )
            if not errors:
                accepted = normalized
                break
            last_errors = errors
            logger.warning(
                "action=translate_structural_reject model=%s book=%s chapter=%s "
                "chunk=%d structural_attempt=%d/%d errors=%s",
                cfg.translator_model, book["slug"], chapter_num,
                chunk_index + 1, structural_attempt, cfg.max_structural_retries,
                sanitize_error("; ".join(errors[:5])),
            )
            if structural_attempt < cfg.max_structural_retries:
                delay = min(5.0, 0.5 * (2 ** (structural_attempt - 1)))
                if delay > 0:
                    cfg.sleep_fn(delay)
        if accepted is None:
            raise PipelineError(
                f"translation structural validation failed for chunk {chunk_index + 1}: "
                + "; ".join(last_errors[:5])
            )
        chunk_translations.append(accepted)

    merged: dict[str, str] = {}
    for chunk_translation in chunk_translations:
        merged.update(chunk_translation)
    errors, normalized_merged = validate_translation(
        merged, verses, context=f"{book['slug']} {chapter_num}"
    )
    if errors:
        raise PipelineError(
            "merged chapter translation failed structural validation: "
            + "; ".join(errors[:5])
        )
    return normalized_merged, chunks, chunk_translations


def translate_revision(
    cfg: Config,
    limiter: RateLimiter,
    logger: logging.Logger,
    book: dict[str, Any],
    chapter_obj: dict[str, Any],
    previous_translation: dict[str, Any],
    audit: dict[str, Any],
) -> dict[str, str]:
    chapter_num = int(chapter_obj["chapter"])
    prompt = build_revision_prompt(book, chapter_obj, previous_translation, audit)
    last_errors: list[str] = []
    for structural_attempt in range(1, cfg.max_structural_retries + 1):
        raw = _call_with_retries(
            cfg,
            limiter,
            logger,
            model=cfg.translator_model,
            prompt=prompt,
            timeout=cfg.timeout,
            action="revision_translate",
            book=book,
            chapter=chapter_num,
            parse_fn=parse_translation_text,
        )
        errors, normalized = validate_translation(
            raw, chapter_obj["verses"], context=f"{book['slug']} {chapter_num} revision"
        )
        if not errors:
            return normalized
        last_errors = errors
        logger.warning(
            "action=revision_structural_reject model=%s book=%s chapter=%s "
            "structural_attempt=%d/%d errors=%s",
            cfg.translator_model, book["slug"], chapter_num,
            structural_attempt, cfg.max_structural_retries,
            sanitize_error("; ".join(errors[:5])),
        )
        if structural_attempt < cfg.max_structural_retries:
            delay = min(5.0, 0.5 * (2 ** (structural_attempt - 1)))
            if delay > 0:
                cfg.sleep_fn(delay)
    raise PipelineError(
        "revision translation failed structural validation: " + "; ".join(last_errors[:5])
    )


def process_chapter(
    cfg: Config,
    limiter: RateLimiter,
    logger: logging.Logger,
    source: dict[str, Any],
    book: dict[str, Any],
    chapter_obj: dict[str, Any],
    tracker: ErrorTracker,
) -> dict[str, Any]:
    """Translate (if needed), cross-audit, revise and materialize one chapter."""
    slug = book["slug"]
    chapter_num = int(chapter_obj["chapter"])
    tpath = cfg.translation_path(slug, chapter_num)
    apath = cfg.audit_path(slug, chapter_num)

    tstate = load_json_safe(tpath)
    astate = load_json_safe(apath)

    existing_ok = False
    if not cfg.force and isinstance(tstate, dict):
        errors, _norm = validate_translation(
            tstate.get("translation"), chapter_obj["verses"],
            context=f"{slug} {chapter_num} existing",
        )
        model = tstate.get("translator_model") or tstate.get("model")
        if not errors and isinstance(model, str) and model:
            if model == cfg.auditor_model and cfg.translator_model != cfg.auditor_model:
                logger.warning(
                    "action=regenerate_translation_reason model_conflict book=%s chapter=%s "
                    "existing_model=%s auditor_model=%s",
                    slug, chapter_num, model, cfg.auditor_model,
                )
            else:
                existing_ok = True

    if not existing_ok:
        logger.info(
            "action=translate_start model=%s book=%s chapter=%s verses=%d",
            cfg.translator_model, slug, chapter_num, len(chapter_obj["verses"]),
        )
        normalized, chunks, chunk_translations = translate_fresh(
            cfg, limiter, logger, book, chapter_obj
        )
        tstate = build_translation_state(
            cfg, book, chapter_obj, chunks, normalized, chunk_translations,
            cfg.translator_model,
        )
        atomic_write_json(tpath, tstate)
        md_exists = (cfg.book_dir(slug) / f"{chapter_num}.md").exists()
        if cfg.force or md_exists:
            drop_chapter_output(cfg, book, chapter_num)
        logger.info(
            "action=translate_complete model=%s book=%s chapter=%s chunks=%d sha=%s",
            cfg.translator_model, slug, chapter_num, len(chunks),
            translation_sha256(tstate["translation"]),
        )
    else:
        logger.info(
            "action=reuse_translation model=%s book=%s chapter=%s",
            (tstate.get("translator_model") or tstate.get("model")),
            slug, chapter_num,
        )

    assert isinstance(tstate, dict)
    base_translation = tstate["translation"]
    base_sha = translation_sha256(base_translation)
    translator_model = tstate.get("translator_model") or tstate.get("model")

    # A previously exhausted failing state with the same auditor/sha is final
    # for this model pair; do not burn more calls on it.
    if (
        not cfg.force
        and isinstance(astate, dict)
        and astate.get("translation_sha256") == base_sha
        and astate.get("auditor_model") == cfg.auditor_model
        and astate.get("translator_model") == translator_model
        and not is_audit_passing(astate)
        and int(tstate.get("revision", 0) or 0) >= MAX_REVISION_CYCLES
    ):
        raise PipelineError(
            "audit remained blocking after maximum revision cycles: "
            + summarize_audit(astate)
        )

    while True:
        translator_model = tstate.get("translator_model") or tstate.get("model")
        if not isinstance(translator_model, str) or not translator_model:
            raise PipelineError("translation state has no translator model")
        if translator_model == cfg.auditor_model:
            raise PipelineError(
                "refusing to audit: auditor_model equals translator_model "
                f"({translator_model})"
            )
        sha = translation_sha256(tstate["translation"])
        revision = int(tstate.get("revision", 0) or 0)
        prompt = build_audit_prompt(book, chapter_obj, tstate["translation"], translator_model)
        logger.info(
            "action=audit_start model=%s book=%s chapter=%s translation_revision=%d sha=%s",
            cfg.auditor_model, slug, chapter_num, revision, sha,
        )
        try:
            audit_raw = _call_with_retries(
                cfg,
                limiter,
                logger,
                model=cfg.auditor_model,
                prompt=prompt,
                timeout=cfg.audit_timeout,
                action="audit",
                book=book,
                chapter=chapter_num,
                parse_fn=parse_audit_text,
            )
        except ModelCallError as exc:
            raise PipelineError(str(exc)) from exc
        passing = is_audit_passing(audit_raw)
        astate = build_audit_state(
            book, chapter_obj, cfg.auditor_model, translator_model, sha,
            audit_raw, revision, astate if isinstance(astate, dict) else None,
        )
        atomic_write_json(apath, astate)
        logger.info(
            "action=audit_complete model=%s book=%s chapter=%s verdict=%s passing=%s "
            "issues=%d sha=%s",
            cfg.auditor_model, slug, chapter_num, audit_raw.get("verdict"), passing,
            len(audit_raw.get("verse_issues", [])), sha,
        )
        if passing:
            result = verify_chapter_state(cfg, book, chapter_obj)
            if not result.verified:
                raise PipelineError(f"post-audit verification failed: {result.reason}")
            materialize_verified_chapter(
                cfg, book, chapter_obj, result.normalized_translation or {}
            )
            update_progress_for_book(cfg, source, book, tracker.get_error())
            logger.info(
                "action=chapter_verified book=%s chapter=%s translator=%s auditor=%s",
                slug, chapter_num, translator_model, cfg.auditor_model,
            )
            return {"status": "verified", "slug": slug, "chapter": chapter_num}

        summary = summarize_audit(audit_raw)
        if revision >= MAX_REVISION_CYCLES:
            raise PipelineError(
                f"audit did not pass after {MAX_REVISION_CYCLES} revision cycles: {summary}"
            )
        logger.warning(
            "action=revision_requested book=%s chapter=%s revision=%d->%d reasons=%s",
            slug, chapter_num, revision, revision + 1, summary,
        )
        try:
            new_translation = translate_revision(
                cfg, limiter, logger, book, chapter_obj, tstate["translation"], audit_raw
            )
        except (ModelCallError, PipelineError) as exc:
            raise PipelineError(f"revision translation failed: {exc}") from exc
        tstate = build_revision_state(
            cfg, book, chapter_obj, tstate, new_translation, cfg.translator_model
        )
        atomic_write_json(tpath, tstate)
        logger.info(
            "action=revision_complete model=%s book=%s chapter=%s revision=%d sha=%s",
            cfg.translator_model, slug, chapter_num, int(tstate["revision"]),
            translation_sha256(tstate["translation"]),
        )


def ensure_missing_outputs(
    cfg: Config, source: dict[str, Any], logger: Optional[logging.Logger] = None
) -> list[str]:
    """Re-materialize verified books whose markdown/book.json outputs are missing."""
    repaired: list[str] = []
    for book in source["books"]:
        results = _scan_book_verified(cfg, book)
        verified_nums = [n for n, r in results.items() if r.verified]
        if not verified_nums:
            continue
        book_dir = cfg.book_dir(book["slug"])
        missing = not (book_dir / "book.json").is_file()
        if not missing:
            for ch_num in verified_nums:
                if not (book_dir / f"{ch_num}.md").is_file():
                    missing = True
                    break
        if missing:
            materialize_book(cfg, book)
            repaired.append(book["slug"])
            if logger is not None:
                logger.info(
                    "action=rematerialize_missing_outputs book=%s verified_chapters=%d",
                    book["slug"], len(verified_nums),
                )
    return repaired


def _process_chapter_task(
    cfg: Config,
    limiter: RateLimiter,
    logger: logging.Logger,
    source: dict[str, Any],
    book: dict[str, Any],
    chapter_obj: dict[str, Any],
    tracker: ErrorTracker,
) -> dict[str, Any]:
    chapter_num = int(chapter_obj["chapter"])
    try:
        chapter_lock = cfg.locks_dir / f"chapter-{book['slug']}-{chapter_num}.lock"
        with locked(chapter_lock):
            if not cfg.force:
                res = verify_chapter_state(cfg, book, chapter_obj)
                if res.verified:
                    ensure_missing_outputs(cfg, {"books": [book]}, logger)
                    logger.info(
                        "action=chapter_skipped_verified book=%s chapter=%s",
                        book["slug"], chapter_num,
                    )
                    return {
                        "status": "skipped",
                        "slug": book["slug"],
                        "chapter": chapter_num,
                    }
            return process_chapter(cfg, limiter, logger, source, book, chapter_obj, tracker)
    except Exception as exc:  # noqa: BLE001 - one chapter must never kill the pool
        if isinstance(exc, PipelineError):
            message = str(exc)
        else:
            message = f"{type(exc).__name__}: {exc}"
        message = sanitize_error(message)
        tracker.record(message)
        logger.error(
            "action=chapter_failed book=%s chapter=%s error=%s",
            book["slug"], chapter_obj["chapter"], message,
        )
        try:
            update_progress_for_book(cfg, source, book, tracker.get_error())
        except Exception:  # pragma: no cover - defensive
            logger.exception("action=progress_update_failed")
        return {
            "status": "failed",
            "slug": book["slug"],
            "chapter": int(chapter_obj["chapter"]),
            "error": message,
        }


# ---------------------------------------------------------------------------
# Main run loop
# ---------------------------------------------------------------------------

def run_pipeline(cfg: Config) -> dict[str, Any]:
    cfg.validate()
    source = load_source(cfg.source_path)
    cfg.state_dir.mkdir(parents=True, exist_ok=True)
    cfg.sandbox_dir.mkdir(parents=True, exist_ok=True)
    cfg.books_dir.mkdir(parents=True, exist_ok=True)
    logger = make_logger(cfg)
    limiter = RateLimiter(
        min_interval=cfg.min_interval,
        cooldown_base=cfg.cooldown_base,
        cooldown_max=cfg.cooldown_max,
        sleep=cfg.sleep_fn,
    )
    selected = select_chapters(source, cfg.book_filter, cfg.chapter_filter)
    if not selected:
        raise ConfigError("no chapters selected")
    tracker = ErrorTracker()
    logger.info(
        "action=run_start translator=%s auditor=%s workers=%d selected_chapters=%d "
        "source=%s force=%s once=%s max_chapters=%s",
        cfg.translator_model, cfg.auditor_model, cfg.workers, len(selected),
        cfg.source_path, cfg.force, cfg.once, cfg.max_chapters,
    )
    rebuild_progress(cfg, source, final=False)
    ensure_missing_outputs(cfg, source, logger)

    forced_pending: set[tuple[str, int]] = set()
    if cfg.force:
        forced_pending = {(b["slug"], int(c["chapter"])) for b, c in selected}
    processed = 0
    idle = 0
    round_no = 0
    final_snapshot: Optional[dict[str, Any]] = None
    try:
        while True:
            round_no += 1
            candidates: list[tuple[dict[str, Any], dict[str, Any]]] = []
            for book, chapter_obj in selected:
                key = (book["slug"], int(chapter_obj["chapter"]))
                if key in forced_pending:
                    candidates.append((book, chapter_obj))
                else:
                    res = verify_chapter_state(cfg, book, chapter_obj)
                    if not res.verified:
                        candidates.append((book, chapter_obj))
            if cfg.max_chapters is not None:
                remaining = cfg.max_chapters - processed
                if remaining <= 0:
                    candidates = []
                else:
                    candidates = candidates[:remaining]
            if not candidates:
                break

            before_verified = sum(
                1 for b, c in selected if verify_chapter_state(cfg, b, c).verified
            )
            for book, chapter_obj in candidates:
                forced_pending.discard((book["slug"], int(chapter_obj["chapter"])))
            logger.info(
                "action=round_start round=%d candidates=%d processed=%d",
                round_no, len(candidates), processed,
            )
            with futures.ThreadPoolExecutor(
                max_workers=max(1, int(cfg.workers)), thread_name_prefix="t189"
            ) as executor:
                future_map = {
                    executor.submit(
                        _process_chapter_task, cfg, limiter, logger, source, book, chapter_obj, tracker
                    ): (book, chapter_obj)
                    for book, chapter_obj in candidates
                }
                for future in futures.as_completed(future_map):
                    book, chapter_obj = future_map[future]
                    try:
                        result = future.result()
                    except Exception as exc:  # pragma: no cover - defensive
                        message = sanitize_error(f"{type(exc).__name__}: {exc}")
                        tracker.record(message)
                        result = {
                            "status": "failed",
                            "slug": book["slug"],
                            "chapter": int(chapter_obj["chapter"]),
                            "error": message,
                        }
                    processed += 1
                    logger.info(
                        "action=task_done round=%d book=%s chapter=%s status=%s error=%s",
                        round_no, result.get("slug"), result.get("chapter"),
                        result.get("status"), result.get("error"),
                    )
            logger.info(
                "action=round_end round=%d processed=%d verified_in_scope=%d/%d",
                round_no, processed,
                sum(1 for b, c in selected if verify_chapter_state(cfg, b, c).verified),
                len(selected),
            )
            if cfg.once:
                break
            all_done = all(verify_chapter_state(cfg, b, c).verified for b, c in selected)
            if all_done:
                break
            if cfg.max_chapters is not None and processed >= cfg.max_chapters:
                break
            after_verified = sum(
                1 for b, c in selected if verify_chapter_state(cfg, b, c).verified
            )
            if after_verified > before_verified:
                idle = 0
            else:
                idle += 1
            idle_limit = max(1, cfg.idle_rounds)
            if idle >= idle_limit:
                logger.warning(
                    "action=idle_limit_reached idle_rounds=%d after_verified=%d",
                    idle, after_verified,
                )
                break
            if cfg.round_sleep > 0:
                cfg.sleep_fn(cfg.round_sleep)
    except KeyboardInterrupt:
        logger.warning("action=run_interrupted")
        final_snapshot = rebuild_progress(
            cfg, source, final=True, runtime_error=tracker.get_error() or "interrupted"
        )
        raise
    finally:
        if final_snapshot is None:
            final_snapshot = rebuild_progress(
                cfg, source, final=True, runtime_error=tracker.get_error()
            )
    logger.info(
        "action=run_finished status=%s chapters_verified=%d/%d verses_verified=%d/%d rounds=%d",
        final_snapshot["status"],
        final_snapshot["totals"]["chapters_verified"],
        final_snapshot["totals"]["chapters"],
        final_snapshot["totals"]["verses_verified"],
        final_snapshot["totals"]["verses"],
        round_no,
    )
    return final_snapshot


# ---------------------------------------------------------------------------
# status / verify-existing / validate-state
# ---------------------------------------------------------------------------

def status_command(cfg: Config) -> dict[str, Any]:
    source = load_source(cfg.source_path)
    snapshot, failures = _compute_progress_data(cfg, source, final=True)
    existing = load_json_safe(cfg.progress_path)
    if isinstance(existing, dict) and existing.get("task") == TASK_ID:
        old_totals = existing.get("totals") if isinstance(existing.get("totals"), dict) else {}
        if old_totals == snapshot["totals"]:
            if snapshot["status"] == "incomplete_errors" and existing.get("status") == "in_progress":
                snapshot["status"] = "in_progress"
            if isinstance(existing.get("models"), dict):
                snapshot["models"] = existing["models"]
            if snapshot["last_error"] is None and existing.get("last_error"):
                snapshot["last_error"] = existing.get("last_error")
        snapshot["progress_updated_at"] = existing.get("updated_at")
    else:
        snapshot["progress_updated_at"] = None
    trans_count = len(list(cfg.translations_dir.glob("*/*.json"))) if cfg.translations_dir.is_dir() else 0
    audit_count = len(list(cfg.audits_dir.glob("*/*.json"))) if cfg.audits_dir.is_dir() else 0
    snapshot["generated_at"] = utc_now()
    snapshot["state_counts"] = {
        "translation_files": trans_count,
        "audit_files": audit_count,
        "failed_or_attempted_unverified": len(failures),
    }
    snapshot["failed_chapters"] = failures
    return snapshot


def verify_existing_command(cfg: Config) -> dict[str, Any]:
    source = load_source(cfg.source_path)
    cfg.books_dir.mkdir(parents=True, exist_ok=True)
    for book in source["books"]:
        materialize_book(cfg, book)
    existing = load_json_safe(cfg.progress_path)
    models = None
    if isinstance(existing, dict) and isinstance(existing.get("models"), dict):
        em = existing["models"]
        if isinstance(em.get("translator"), str) and isinstance(em.get("auditor"), str):
            models = {"translator": em["translator"], "auditor": em["auditor"]}
    return rebuild_progress(cfg, source, final=True, models=models)


def _compare_book_json(
    actual: dict[str, Any], expected: dict[str, Any], label: str, errors: list[str]
) -> None:
    scalar_keys = (
        "schema_version", "task", "order", "id", "name", "slug", "testament",
        "language", "book_verified", "chapter_count", "verse_count",
        "verified_chapters", "verified_verses",
    )
    for key in scalar_keys:
        if actual.get(key) != expected.get(key):
            errors.append(
                f"{label}: book.json field {key!r} mismatch "
                f"(expected {expected.get(key)!r}, got {actual.get(key)!r})"
            )
    ach = actual.get("chapters")
    ech = expected["chapters"]
    if not isinstance(ach, list):
        errors.append(f"{label}: book.json 'chapters' is not a list")
        return
    if len(ach) != len(ech):
        errors.append(
            f"{label}: book.json has {len(ach)} chapters, expected {len(ech)}"
        )
        return
    chapter_keys = (
        "chapter", "verse_count", "verified", "translator_model", "auditor_model",
        "verified_at", "markdown", "verses",
    )
    for a_ch, e_ch in zip(ach, ech):
        if not isinstance(a_ch, dict):
            errors.append(f"{label}: book.json has non-object chapter entry")
            continue
        for key in chapter_keys:
            if a_ch.get(key) != e_ch.get(key):
                errors.append(
                    f"{label}: book.json chapter {e_ch.get('chapter')} field {key!r} mismatch"
                )
                break


def validate_state_command(cfg: Config) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    source = load_source(cfg.source_path)
    all_results: dict[str, dict[int, VerifyResult]] = {}
    for book in source["books"]:
        slug = book["slug"]
        results: dict[int, VerifyResult] = {}
        for chapter_obj in book["chapters"]:
            ch_num = int(chapter_obj["chapter"])
            tpath = cfg.translation_path(slug, ch_num)
            apath = cfg.audit_path(slug, ch_num)
            tstate = None
            astate = None
            try:
                tstate = load_json_strict(tpath)
            except ValueError as exc:
                errors.append(f"{slug} {ch_num}: {exc}")
            try:
                astate = load_json_strict(apath)
            except ValueError as exc:
                errors.append(f"{slug} {ch_num}: {exc}")
            res = verify_chapter_state(
                cfg, book, chapter_obj, tstate=tstate, astate=astate, load_states=False
            )
            results[ch_num] = res
            md_path = cfg.book_dir(slug) / f"{ch_num}.md"
            if res.verified:
                expected_md = _render_from_result(book, chapter_obj, res)
                if not md_path.is_file():
                    errors.append(f"{slug} {ch_num}: verified chapter markdown missing ({md_path})")
                else:
                    try:
                        actual_md = md_path.read_text(encoding="utf-8")
                    except OSError as exc:
                        errors.append(f"{slug} {ch_num}: cannot read markdown ({exc})")
                    else:
                        if actual_md != expected_md:
                            errors.append(f"{slug} {ch_num}: markdown does not match verified translation")
            else:
                if md_path.exists():
                    errors.append(
                        f"{slug} {ch_num}: markdown exists for unverified chapter ({res.reason})"
                    )
                if tstate is not None or astate is not None:
                    warnings.append(f"{slug} {ch_num}: unverified state present: {res.reason}")
        all_results[slug] = results
        expected_obj, verified_count = build_book_json(book, results)
        bj_path = cfg.book_dir(slug) / "book.json"
        if verified_count > 0:
            if not bj_path.is_file():
                errors.append(f"{slug}: book.json missing for book with verified chapters")
            else:
                try:
                    actual_obj = load_json_strict(bj_path)
                except ValueError as exc:
                    errors.append(f"{slug}: {exc}")
                    actual_obj = None
                if actual_obj is not None:
                    _compare_book_json(actual_obj, expected_obj, slug, errors)
        else:
            if bj_path.exists():
                errors.append(f"{slug}: stale book.json exists with zero verified chapters")

    computed, failures = _compute_progress_data(cfg, source, final=False)
    prog = None
    try:
        prog = load_json_strict(cfg.progress_path)
    except ValueError as exc:
        errors.append(f"progress.json: {exc}")
    if prog is None:
        errors.append("progress.json: missing")
    else:
        if prog.get("schema_version") != SCHEMA_VERSION:
            errors.append("progress.json: schema_version mismatch")
        if prog.get("task") != TASK_ID:
            errors.append("progress.json: task mismatch")
        if prog.get("totals") != computed["totals"]:
            errors.append(
                f"progress.json: totals mismatch (expected {computed['totals']}, got {prog.get('totals')})"
            )
        allowed = {"not_started", "in_progress", "complete", "incomplete_errors"}
        status = prog.get("status")
        if status not in allowed:
            errors.append(f"progress.json: invalid status {status!r}")
        totals = computed["totals"]
        all_verified = totals["chapters"] > 0 and totals["chapters_verified"] == totals["chapters"]
        if all_verified and status != "complete":
            errors.append(f"progress.json: all chapters verified but status is {status!r}")
        if status == "complete" and not all_verified:
            errors.append("progress.json: status 'complete' but not all chapters verified")
        bp_actual = prog.get("book_progress")
        bp_expected = computed["book_progress"]
        if not isinstance(bp_actual, list):
            errors.append("progress.json: book_progress is not a list")
        else:
            actual_by_slug = {
                b.get("slug"): b for b in bp_actual if isinstance(b, dict)
            }
            if len(actual_by_slug) != len(bp_expected) or len(bp_actual) != len(bp_expected):
                errors.append("progress.json: book_progress entries mismatch source books")
            for entry in bp_expected:
                actual_entry = actual_by_slug.get(entry["slug"])
                if actual_entry is None:
                    errors.append(f"progress.json: missing book_progress entry for {entry['slug']}")
                    continue
                for key, value in entry.items():
                    if actual_entry.get(key) != value:
                        errors.append(
                            f"progress.json: book_progress {entry['slug']} field {key!r} mismatch"
                        )
        models = prog.get("models")
        if not isinstance(models, dict) or not all(
            isinstance(models.get(k), str) and models.get(k) for k in ("translator", "auditor")
        ):
            errors.append("progress.json: models missing/invalid")

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "summary": {
            "books": computed["totals"]["books"],
            "chapters_total": computed["totals"]["chapters"],
            "chapters_verified": computed["totals"]["chapters_verified"],
            "verses_total": computed["totals"]["verses"],
            "verses_verified": computed["totals"]["verses_verified"],
            "failed_or_attempted_unverified": len(failures),
        },
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _script_default_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _parse_books_arg(values: Optional[list[str]]) -> Optional[list[str]]:
    if not values:
        return None
    result: list[str] = []
    for value in values:
        for part in str(value).split(","):
            part = part.strip()
            if part and part not in result:
                result.append(part)
    return result or None


def _parse_chapters_arg(values: Optional[list[str]]) -> Optional[list[int]]:
    if not values:
        return None
    numbers: set[int] = set()
    for value in values:
        for part in str(value).split(","):
            part = part.strip()
            if not part:
                continue
            try:
                if "-" in part:
                    start_s, end_s = part.split("-", 1)
                    start, end = int(start_s), int(end_s)
                    if start < 1 or end < start:
                        raise ValueError
                    numbers.update(range(start, end + 1))
                else:
                    number = int(part)
                    if number < 1:
                        raise ValueError
                    numbers.add(number)
            except ValueError as exc:
                raise ConfigError(f"invalid --chapters value: {part!r}") from exc
    return sorted(numbers) or None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pipeline.py",
        description=(
            "T-189 resumable Bible translation + cross-audit pipeline using the local "
            "opencode CLI. Default command is 'run'."
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--root", default=None,
        help="repository root (default: parent of scripts/ or $T189_ROOT)",
    )
    common.add_argument(
        "--source", default=None,
        help="source JSON path (default: <root>/sources/source_text.json)",
    )

    p_run = sub.add_parser(
        "run", parents=[common],
        help="translate + audit chapters (default command)",
    )
    p_run.add_argument(
        "--workers", type=int, default=None,
        help=f"concurrent chapter workers (default: $T189_WORKERS or {DEFAULT_WORKERS})",
    )
    p_run.add_argument(
        "--books", action="append", default=None,
        help="comma-separated book slugs (or ids) to process; may be repeated",
    )
    p_run.add_argument(
        "--chapters", action="append", default=None,
        help="comma-separated chapter numbers (or ranges like 1-3) applied to selected books",
    )
    p_run.add_argument("--max-chapters", type=int, default=None,
                       help="limit total chapters processed this invocation (smoke tests)")
    p_run.add_argument("--force", action="store_true",
                       help="ignore existing verified state and regenerate selected chapters")
    p_run.add_argument("--once", action="store_true",
                       help="single pass only (no continuous retry rounds)")
    p_run.add_argument("--translator-model", default=DEFAULT_TRANSLATOR_MODEL)
    p_run.add_argument("--auditor-model", default=DEFAULT_AUDITOR_MODEL)
    p_run.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT,
                       help="translation/revision subprocess timeout in seconds (default 180)")
    p_run.add_argument("--audit-timeout", type=float, default=DEFAULT_AUDIT_TIMEOUT,
                       help="audit subprocess timeout in seconds (default 240)")
    p_run.add_argument("--retry-max", type=int, default=DEFAULT_RETRY_MAX,
                       help="max transport attempts per model call (default 8)")
    p_run.add_argument("--idle-rounds", type=int, default=DEFAULT_IDLE_ROUNDS,
                       help="stop continuous mode after this many rounds without progress")
    p_run.add_argument("--min-interval", type=float, default=DEFAULT_MIN_INTERVAL,
                       help="minimum seconds between calls per model (default 0.5)")
    p_run.add_argument("--cooldown-base", type=float, default=DEFAULT_COOLDOWN_BASE,
                       help="shared base cooldown in seconds after rate-limit signals")
    p_run.add_argument("--round-sleep", type=float, default=DEFAULT_ROUND_SLEEP,
                       help="seconds to sleep between continuous rounds (default 15)")
    p_run.add_argument("--max-structural-retries", type=int,
                       default=DEFAULT_MAX_STRUCTURAL_RETRIES,
                       help="structural rejection retries per translation chunk/chapter")

    sub.add_parser("status", parents=[common],
                   help="print machine-readable state/progress summary")
    sub.add_parser("verify-existing", parents=[common],
                   help="re-hash/verify existing state and re-materialize outputs (no model calls)")
    sub.add_parser("validate-state", parents=[common],
                   help="validate existing state and outputs, report inconsistencies")
    return parser


def config_from_args(args: argparse.Namespace) -> Config:
    root_arg = getattr(args, "root", None) or os.environ.get("T189_ROOT") or str(_script_default_root())
    root = Path(root_arg).expanduser().resolve()
    source_arg = getattr(args, "source", None)
    source_path = Path(source_arg).expanduser() if source_arg else None

    workers_arg = getattr(args, "workers", None)
    if workers_arg is None:
        env_workers = os.environ.get("T189_WORKERS")
        if env_workers:
            try:
                workers_arg = int(env_workers)
            except ValueError as exc:
                raise ConfigError(f"invalid T189_WORKERS={env_workers!r}") from exc
        else:
            workers_arg = DEFAULT_WORKERS

    cfg = Config(
        root=root,
        source_path=source_path,
        translator_model=getattr(args, "translator_model", DEFAULT_TRANSLATOR_MODEL),
        auditor_model=getattr(args, "auditor_model", DEFAULT_AUDITOR_MODEL),
        workers=int(workers_arg),
        max_chapters=getattr(args, "max_chapters", None),
        force=bool(getattr(args, "force", False)),
        once=bool(getattr(args, "once", False)),
        timeout=float(getattr(args, "timeout", DEFAULT_TIMEOUT)),
        audit_timeout=float(getattr(args, "audit_timeout", DEFAULT_AUDIT_TIMEOUT)),
        retry_max=int(getattr(args, "retry_max", DEFAULT_RETRY_MAX)),
        idle_rounds=int(getattr(args, "idle_rounds", DEFAULT_IDLE_ROUNDS)),
        min_interval=float(getattr(args, "min_interval", DEFAULT_MIN_INTERVAL)),
        cooldown_base=float(getattr(args, "cooldown_base", DEFAULT_COOLDOWN_BASE)),
        round_sleep=float(getattr(args, "round_sleep", DEFAULT_ROUND_SLEEP)),
        max_structural_retries=int(
            getattr(args, "max_structural_retries", DEFAULT_MAX_STRUCTURAL_RETRIES)
        ),
        book_filter=_parse_books_arg(getattr(args, "books", None)),
        chapter_filter=_parse_chapters_arg(getattr(args, "chapters", None)),
    )
    return cfg


def main(argv: Optional[list[str]] = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if not raw_argv:
        raw_argv = ["run"]
    elif raw_argv[0] not in COMMANDS and raw_argv[0] not in ("-h", "--help"):
        raw_argv = ["run"] + raw_argv
    parser = build_parser()
    args = parser.parse_args(raw_argv)
    try:
        cfg = config_from_args(args)
        if args.command == "run":
            snapshot = run_pipeline(cfg)
            print(json.dumps(snapshot, ensure_ascii=False, indent=2))
            if snapshot["status"] == "complete":
                return 0
            if snapshot["status"] == "incomplete_errors":
                return 1
            return 0
        if args.command == "status":
            snapshot = status_command(cfg)
            print(json.dumps(snapshot, ensure_ascii=False, indent=2))
            return 0
        if args.command == "verify-existing":
            snapshot = verify_existing_command(cfg)
            print(json.dumps(snapshot, ensure_ascii=False, indent=2))
            return 0
        if args.command == "validate-state":
            report = validate_state_command(cfg)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0 if report.get("ok") else 1
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except PipelineError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("error: interrupted", file=sys.stderr)
        return 130
    return 2


if __name__ == "__main__":
    sys.exit(main())

