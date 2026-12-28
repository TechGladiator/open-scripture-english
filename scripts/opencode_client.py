#!/usr/bin/env python3
"""Thin, resilient wrapper around the local ``opencode run`` CLI.

Only stdlib is used.  All model calls go through::

    opencode run --model <model> --format json --archived <prompt>

The CLI emits JSON-lines events; ``type == "text"`` event parts are
concatenated and handed to a caller supplied parser.  The client implements:

* a shared, thread-safe global cooldown + per-model minimum interval,
* subprocess timeouts,
* retries with exponential backoff and jitter for transport, exit-code and
  parse errors, with rate-limit/quota detection.
"""

from __future__ import annotations

import json
import random
import re
import subprocess
import threading
import time
from typing import Any, Callable, Optional

RATE_LIMIT_RE = re.compile(
    r"rate[\s_-]?limit|quota|429|overloaded|too many requests|resource exhausted|"
    r"timed?\s*out|timeout|try again later|service unavailable|503|529|502|504",
    re.IGNORECASE,
)


class ParseError(ValueError):
    """Raised when model output cannot be parsed as the expected payload."""


class DuplicateKeyError(ValueError):
    """Raised when a JSON object contains duplicate keys."""


class ModelCallError(RuntimeError):
    """Raised when a model call fails after exhausting all retries."""


def _pairs_hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise DuplicateKeyError(f"duplicate JSON key: {key!r}")
        obj[key] = value
    return obj


def _loads_strict(text: str) -> Any:
    return json.loads(text, object_pairs_hook=_pairs_hook)


def extract_text_from_events(stdout: str) -> str:
    """Concatenate ``type == "text"`` parts from opencode JSON-lines output."""
    texts: list[str] = []
    errors: list[str] = []
    for raw_line in (stdout or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        etype = event.get("type")
        if etype == "text":
            part = event.get("part")
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                texts.append(part["text"])
            elif isinstance(event.get("text"), str):
                texts.append(event["text"])
            elif isinstance(event.get("content"), str):
                texts.append(event["content"])
        elif etype == "error":
            err = event.get("error", event)
            try:
                errors.append(json.dumps(err, ensure_ascii=False)[:600])
            except (TypeError, ValueError):
                errors.append(str(err)[:600])
    if not texts and errors:
        raise ParseError("model returned error event(s): " + "; ".join(errors))
    if not texts:
        raise ParseError("no text parts found in opencode JSON output")
    return "".join(texts)


def _iter_json_object_candidates(text: str):
    """Yield balanced ``{...}`` substrings, starting at each ``{``."""
    n = len(text)
    for start in range(n):
        if text[start] != "{":
            continue
        depth = 0
        in_string = False
        escaped = False
        for i in range(start, n):
            ch = text[i]
            if in_string:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    in_string = False
                continue
            if ch == '"':
                in_string = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    yield text[start : i + 1]
                    break


def extract_json_object(text: str) -> dict[str, Any]:
    """Extract exactly one JSON object from model text.

    Tolerates surrounding whitespace, leading/trailing chatter, and one layer
    of markdown code fences.  Rejects duplicate keys and non-object top levels.
    """
    if not isinstance(text, str):
        raise ParseError("model output is not a string")
    cleaned = text.strip().lstrip("\ufeff").strip()
    if not cleaned:
        raise ParseError("empty model output")

    candidates: list[str] = []
    stripped_fence = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    stripped_fence = re.sub(r"\s*```$", "", stripped_fence).strip()
    if stripped_fence and stripped_fence != cleaned:
        candidates.append(stripped_fence)
    candidates.append(cleaned)
    candidates.extend(_iter_json_object_candidates(cleaned))

    seen: set[str] = set()
    errors: list[str] = []
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        try:
            value = _loads_strict(candidate)
        except DuplicateKeyError as exc:
            errors.append(str(exc))
            continue
        except (json.JSONDecodeError, ValueError) as exc:
            errors.append(str(exc))
            continue
        if not isinstance(value, dict):
            errors.append("top-level JSON value is not an object")
            continue
        return value
    detail = errors[0] if errors else "no JSON object found"
    raise ParseError(f"could not extract JSON object: {detail}")


class RateLimiter:
    """Shared global cooldown and per-model minimum interval."""

    def __init__(
        self,
        min_interval: float = 0.0,
        cooldown_base: float = 15.0,
        cooldown_max: float = 300.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.min_interval = max(0.0, float(min_interval))
        self.cooldown_base = max(0.0, float(cooldown_base))
        self.cooldown_max = max(self.cooldown_base, float(cooldown_max))
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._pause_until = 0.0
        self._last_call: dict[str, float] = {}

    def cooldown(self, seconds: float) -> None:
        """Pause *all* workers for at least ``seconds`` from now."""
        seconds = max(0.0, float(seconds))
        with self._lock:
            target = self._clock() + seconds
            if target > self._pause_until:
                self._pause_until = target

    def pause_remaining(self) -> float:
        with self._lock:
            return max(0.0, self._pause_until - self._clock())

    def wait(self, model: str) -> None:
        """Block until this worker may start a call for ``model``."""
        while True:
            with self._lock:
                now = self._clock()
                ready_at = self._last_call.get(model, float("-inf")) + self.min_interval
                target = max(self._pause_until, ready_at)
                delay = target - now
                if delay <= 0:
                    self._last_call[model] = now
                    return
            self._sleep(min(delay, 0.5) if delay > 0.5 else delay)


def _sanitize_error(text: str, limit: int = 500) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    return text[:limit]


def call_model(
    *,
    model: str,
    prompt: str,
    timeout: float,
    retry_max: int,
    limiter: RateLimiter,
    sandbox_dir: Any,
    logger: Any,
    action: str,
    book: str,
    chapter: Any,
    parse_fn: Callable[[str], Any],
    runner: Optional[Callable[..., Any]] = None,
    cooldown_base: float = 15.0,
    cooldown_max: float = 300.0,
    backoff_base: float = 1.0,
    backoff_max: float = 30.0,
    sleep_fn: Callable[[float], None] = time.sleep,
    rand_fn: Callable[[float, float], float] = random.uniform,
) -> Any:
    """Run one model call with retries, returning ``parse_fn(text)``."""
    runner = runner or subprocess.run
    cmd = ["opencode", "run", "--model", model, "--format", "json", "--archived", prompt]
    max_attempts = max(1, int(retry_max))
    last_error = "unknown error"
    rate_streak = 0

    for attempt in range(1, max_attempts + 1):
        limiter.wait(model)
        rate_limited = False
        try:
            proc = runner(
                cmd,
                cwd=str(sandbox_dir),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            last_error = f"timeout after {timeout}s"
            rate_limited = True
        except FileNotFoundError as exc:
            raise ModelCallError(f"opencode CLI not found: {exc}") from exc
        except OSError as exc:
            last_error = f"OS error: {exc}"
            rate_limited = False
        else:
            stdout = proc.stdout or ""
            stderr = proc.stderr or ""
            returncode = proc.returncode
            if returncode != 0:
                last_error = f"exit {returncode}: {_sanitize_error(stderr or stdout)}"
                rate_limited = bool(RATE_LIMIT_RE.search(f"{stderr}\n{stdout[:4000]}"))
            else:
                try:
                    text = extract_text_from_events(stdout)
                    return parse_fn(text)
                except ParseError as exc:
                    last_error = f"parse error: {_sanitize_error(str(exc))}"
                    rate_limited = bool(RATE_LIMIT_RE.search(str(exc)))

        if rate_limited:
            rate_streak += 1
            cooldown = min(
                max(0.0, cooldown_max),
                max(0.0, cooldown_base) * (2 ** (rate_streak - 1)),
            )
            if cooldown > 0:
                limiter.cooldown(cooldown)
            logger.warning(
                "action=%s model=%s book=%s chapter=%s attempt=%d/%d "
                "rate_limited=true cooldown=%.1fs error=%s",
                action, model, book, chapter, attempt, max_attempts, cooldown, last_error,
            )
        else:
            rate_streak = 0
            logger.warning(
                "action=%s model=%s book=%s chapter=%s attempt=%d/%d "
                "retry_backoff=true error=%s",
                action, model, book, chapter, attempt, max_attempts, last_error,
            )
            if attempt < max_attempts:
                base_delay = min(float(backoff_max), float(backoff_base) * (2 ** (attempt - 1)))
                delay = base_delay + rand_fn(0.0, max(0.0, base_delay * 0.5))
                if delay > 0:
                    sleep_fn(delay)

    raise ModelCallError(f"{action} failed after {max_attempts} attempts: {last_error}")
