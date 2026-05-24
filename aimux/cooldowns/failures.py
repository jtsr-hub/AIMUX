"""Map a launched CLI's ``(exit_code, output)`` to a structured failure.

The classifier here is intentionally pattern-driven so that small upstream
phrasing changes (rate-limit copy, etc.) only need a new substring rather
than a code change.
"""

from __future__ import annotations

from aimux.util.text import truncate

import datetime as dt
import re
from pathlib import Path

from aimux.cooldowns.manager import utc_now
from aimux.types import FailureInfo, FailureType



def read_output_excerpt(path: Path, max_chars: int = 12_000) -> str:
    if not path.exists():
        return ""
    try:
        data = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return data[-max_chars:]


def normalize_tool_output_for_failure(output: str) -> str:
    text = re.sub(r"\x1b\][^\x07]*(?:\x07|\x1b\\)", " ", output)
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", " ", text)
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


_RESET_TS_PATTERNS = (
    re.compile(r"resets?\s*at\s*[|: ]\s*(\d{10,13})"),
    re.compile(r"limit\s*reached\s*\|\s*(\d{10,13})"),
    re.compile(r"limit\s*\|\s*(\d{10,13})"),
    re.compile(r"retry\s*after[:\s]+(\d+)\s*(seconds?|secs?|minutes?|mins?|hours?|hrs?)"),
    re.compile(r"try again in\s+(\d+)\s*(seconds?|secs?|minutes?|mins?|hours?|hrs?)"),
    re.compile(r"available again in\s+(\d+)\s*(seconds?|secs?|minutes?|mins?|hours?|hrs?)"),
    re.compile(r"resets?\s*at\s*[|: ]\s*(\d{4}-\d{2}-\d{2}t\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:z|[+-]\d{2}:?\d{2})?)"),
)


def _seconds_for_unit(amount: int, unit: str) -> int:
    unit = unit.lower()
    if unit.startswith("hour") or unit.startswith("hr"):
        return amount * 3600
    if unit.startswith("min"):
        return amount * 60
    return amount


def parse_reset_time(text: str) -> dt.datetime | None:
    for pattern in _RESET_TS_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        groups = match.groups()
        first = groups[0]
        if first.isdigit():
            value = int(first)
            if len(groups) >= 2 and groups[1]:
                seconds = _seconds_for_unit(value, groups[1])
                return utc_now() + dt.timedelta(seconds=seconds)
            ts = value / 1000 if value > 10_000_000_000 else value
            try:
                return dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc)
            except (OverflowError, OSError, ValueError):
                continue
        try:
            parsed = dt.datetime.fromisoformat(first.replace("z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=dt.timezone.utc)
            return parsed
        except ValueError:
            continue
    return None


def classify_failure(exit_code: int | None, output: str) -> FailureInfo:
    normalized_output = normalize_tool_output_for_failure(output)
    text = normalized_output.lower()
    excerpt = truncate(output.strip(), 500)
    reset_at = parse_reset_time(text)
    if exit_code == 130 or "keyboardinterrupt" in text or "sigint" in text:
        return FailureInfo(FailureType.USER_CANCELLED, exit_code, excerpt, output)
    if exit_code == 127 or "command not found" in text or "executable not found" in text:
        return FailureInfo(FailureType.TOOL_NOT_FOUND, exit_code, excerpt, output)
    patterns: list[tuple[FailureType, tuple[str, ...]]] = [
        (
            FailureType.CONTEXT_TOO_LARGE,
            (
                "context length",
                "context window",
                "prompt is too long",
                "too many tokens",
                "maximum context",
                "input is too long",
            ),
        ),
        (
            FailureType.RATE_LIMIT,
            ("rate limit", "rate_limit", "too many requests", "429", "temporarily rate limited"),
        ),
        (
            FailureType.QUOTA_EXCEEDED,
            (
                "quota exceeded",
                "quota_exceeded",
                "insufficient quota",
                "insufficient credits",
                "billing limit",
                "credit balance",
                "payment required",
                "out of credits",
                "no credits left",
                "balance exhausted",
                "balance is too low",
            ),
        ),
        (
            FailureType.USAGE_LIMIT,
            (
                "usage limit",
                "usage_limit",
                "usage limit reached",
                "claude usage limit",
                "claude ai usage limit",
                "try again later",
                "resets at",
                "limit resets",
                "come back later",
                "chatgpt plan",
                "chatgpt subscription",
                "subscription limit",
                "plan limit",
                "plan usage",
                "5h reset",
                "5-hour reset",
                "weekly limit",
                "session limit",
                "messages remaining",
                "you've reached your",
                "you have reached your",
                "you have hit your",
                "you've hit your",
                "reached your usage",
                "reached the limit",
                "reached your limit",
                "reached your monthly",
                "reached your weekly",
            ),
        ),
        (
            FailureType.AUTH_ERROR,
            (
                "unauthorized",
                "authentication",
                "not authenticated",
                "login required",
                "invalid api key",
                "invalid token",
                "invalid bearer",
                "session expired",
                "token expired",
                "please sign in",
                "please log in",
                "re-authenticate",
                "reauthenticate",
            ),
        ),
        (
            FailureType.INVALID_MODEL_NAME,
            (
                "invalid model",
                "not a valid model",
                "unsupported model",
                "model does not exist",
                "unknown --model",
                "argument --model",
            ),
        ),
        (
            FailureType.MODEL_UNAVAILABLE,
            (
                "model not found",
                "model unavailable",
                "unknown model",
                "not available for your account",
                "issue with the selected model",
                "may not exist or you may not have access",
            ),
        ),
        (
            FailureType.PERMISSION_DENIED,
            (
                "auto-rejecting",
                "auto-reject",
                "rejected permission to use this specific tool call",
                "user rejected permission",
                "permission denied by user",
            ),
        ),
    ]
    for failure_type, needles in patterns:
        if any(needle in text for needle in needles):
            return FailureInfo(failure_type, exit_code, excerpt, output, reset_at=reset_at)
    return FailureInfo(FailureType.UNKNOWN, exit_code, excerpt, output, reset_at=reset_at)


def failure_allows_retry(failure_type: FailureType) -> bool:
    return failure_type not in {FailureType.USER_CANCELLED}


__all__ = [
    "classify_failure",
    "failure_allows_retry",
    "normalize_tool_output_for_failure",
    "parse_reset_time",
    "read_output_excerpt",
    "_seconds_for_unit",
]
