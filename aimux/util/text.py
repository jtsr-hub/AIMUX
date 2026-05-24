"""Tiny shared text helpers.

Lives in :mod:`aimux.util` so subpackages don't have to import from
:mod:`aimux._monolith` for these.
"""

from __future__ import annotations


def truncate(text: str, limit: int) -> str:
    """Clip *text* to *limit* characters and append a one-line note."""
    if len(text) <= limit:
        return text
    omitted = len(text) - limit
    return text[:limit] + f"\n\n[truncated: omitted {omitted} characters]\n"


def section(title: str, body: str) -> str:
    """Render a markdown-ish section. Returns "" when *body* is empty."""
    body = body.strip()
    if not body:
        return ""
    return f"## {title}\n\n{body}\n"


__all__ = ["truncate", "section"]
