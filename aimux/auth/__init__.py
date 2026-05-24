"""``/auth`` slash command — wraps ``claude auth`` and ``opencode providers``.

Never reads token files directly; only inspects the upstream CLI output
(``claude auth status``, ``opencode providers``). Falls back to ``Wrapper
failed`` hint if the parsing layer drifts.
"""

from __future__ import annotations

from aimux.auth.wrappers import (
    _AUTH_RAW_FALLBACK_HINT,
    _get_claude_auth,
    _get_opencode_providers,
    _models_by_provider,
    _parse_opencode_providers,
    _run_inherit,
    auth_login,
    auth_logout,
    auth_status,
)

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
