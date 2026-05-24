"""Implementation of ``/auth`` over the upstream CLIs."""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from typing import Any, TYPE_CHECKING

from aimux import _monolith as _mono
from aimux.rendering.renderer import get_renderer

if TYPE_CHECKING:  # pragma: no cover
    from aimux.rendering.renderer import TerminalRenderer


_AUTH_RAW_FALLBACK_HINT = "Wrapper failed. Run the raw command manually:\n  {cmd}"


def _parse_opencode_providers(text: str) -> list[dict[str, str]]:
    cleaned = re.sub(r"\x1b\][^\x07]*(?:\x07|\x1b\\)", "", text)
    cleaned = re.sub(r"\x1b\[[0-9;]*m", "", cleaned)
    out: list[dict[str, str]] = []
    for raw in cleaned.splitlines():
        line = raw.strip()
        for prefix in ("│", "┌", "└", "├", "●", "○", "•"):
            line = line.lstrip(prefix).strip()
        if not line or "credentials" in line.lower():
            continue
        parts = line.split()
        if len(parts) >= 2 and parts[-1].lower() in {"oauth", "api", "token", "env"}:
            method = parts[-1].lower()
            name = " ".join(parts[:-1]).strip()
            if name:
                out.append({"name": name, "method": method})
    return out


def _get_opencode_providers() -> list[dict[str, str]] | None:
    try:
        proc = subprocess.run(["opencode", "providers", "list"], capture_output=True, text=True, timeout=15, check=False)
    except (FileNotFoundError, OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return _parse_opencode_providers(proc.stdout or "")


def _get_claude_auth() -> dict[str, Any] | None:
    try:
        proc = subprocess.run(["claude", "auth", "status"], capture_output=True, text=True, timeout=15, check=False)
    except (FileNotFoundError, OSError, subprocess.TimeoutExpired):
        return None
    text = (proc.stdout or "").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def _models_by_provider(config: dict[str, Any]) -> dict[str, tuple[int, int]]:
    """Returns provider -> (enabled_count, total_count)."""
    counts: dict[str, list[int]] = {}
    for entry in (config.get("models") or []):
        provider = (entry.get("provider") or "?").lower()
        bucket = counts.setdefault(provider, [0, 0])
        bucket[1] += 1
        if bool(entry.get("enabled", True)):
            bucket[0] += 1
    return {p: (vals[0], vals[1]) for p, vals in counts.items()}


def auth_status(renderer: TerminalRenderer | None = None) -> None:
    config = _mono.load_config()
    renderer = renderer or get_renderer(config)
    by_provider = _models_by_provider(config)

    claude_auth = _get_claude_auth()
    opencode_auth = _get_opencode_providers()

    lines: list[str] = []
    lines.append("anthropic (via claude):")
    if claude_auth is None:
        lines.append("  status: claude CLI missing or unresponsive")
    elif not claude_auth.get("loggedIn"):
        lines.append("  status: not logged in   (run: /auth login anthropic)")
    else:
        method = claude_auth.get("authMethod") or "?"
        email = claude_auth.get("email") or "?"
        sub = claude_auth.get("subscriptionType") or "?"
        lines.append(f"  status: logged in  ({method}, {sub}, {email})")
    enabled, total = by_provider.get("anthropic", (0, 0))
    lines.append(f"  models: {enabled}/{total} enabled in config")

    lines.append("")
    lines.append("opencode providers:")
    if opencode_auth is None:
        lines.append("  status: opencode CLI missing or unresponsive")
    elif not opencode_auth:
        lines.append("  status: no providers authenticated   (run: /auth login <provider>)")
    else:
        seen_keys: set[str] = set()
        for entry in opencode_auth:
            name = entry["name"]
            key = name.lower().replace(" ", "")
            seen_keys.add(key)
            enabled, total = by_provider.get(key, (0, 0))
            lines.append(f"  {name:15} method={entry['method']:6}  models: {enabled}/{total} enabled")
        # Flag providers with enabled models but no auth
        for provider, (enabled, total) in by_provider.items():
            if provider in {"anthropic", "opencode"}:
                continue
            if provider in seen_keys:
                continue
            if enabled > 0:
                lines.append(f"  {provider:15} method=?      models: {enabled}/{total} enabled  ⚠ no auth visible")
    renderer._section("Auth Status", lines, "model")


def _run_inherit(argv: list[str]) -> int:
    try:
        return subprocess.run(argv, check=False).returncode
    except FileNotFoundError:
        return 127


def auth_login(provider: str | None, renderer: TerminalRenderer | None = None) -> None:
    renderer = renderer or get_renderer({})
    if not provider:
        renderer.warning("Usage: /auth login <provider>   (e.g. anthropic, openai, deepseek)")
        return
    target = provider.strip().lower()
    if target in {"anthropic", "claude"}:
        argv = ["claude", "auth", "login"]
    else:
        argv = ["opencode", "providers", "login"]
        renderer.info(f"Launching opencode providers login (pick '{provider}' when prompted)...")
    rc = _run_inherit(argv)
    if rc != 0:
        renderer.warning(_AUTH_RAW_FALLBACK_HINT.format(cmd=" ".join(shlex.quote(a) for a in argv)))


def auth_logout(provider: str | None, renderer: TerminalRenderer | None = None) -> None:
    renderer = renderer or get_renderer({})
    if not provider:
        renderer.warning("Usage: /auth logout <provider>")
        return
    target = provider.strip().lower()
    if target in {"anthropic", "claude"}:
        argv = ["claude", "auth", "logout"]
    else:
        argv = ["opencode", "providers", "logout"]
    rc = _run_inherit(argv)
    if rc != 0:
        renderer.warning(_AUTH_RAW_FALLBACK_HINT.format(cmd=" ".join(shlex.quote(a) for a in argv)))



__all__ = [
    "_AUTH_RAW_FALLBACK_HINT",
    "_get_claude_auth",
    "_get_opencode_providers",
    "_models_by_provider",
    "_parse_opencode_providers",
    "_run_inherit",
    "auth_login",
    "auth_logout",
    "auth_status",
]
