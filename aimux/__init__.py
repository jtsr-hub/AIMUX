"""AIMUX — terminal-native AI multiplexer.

The package is currently a thin wrapper around ``aimux._monolith``, which still
holds the bulk of the implementation. The Fase A refactor is incrementally
extracting modules out of ``_monolith`` into proper submodules; until that
finishes, this ``__init__`` re-exports the public API so that
``import aimux as ai`` keeps working byte-for-byte for tests and embedders.
"""

from __future__ import annotations

# Re-export everything the monolith already exposes (names without leading
# underscore, plus an explicit list of underscore-prefixed names that the
# test suite consumes).
from aimux._monolith import *  # noqa: F401,F403
from aimux._monolith import (  # noqa: F401
    __version__,
    _extra_args_insertion_index,
    _extract_first_json_object,
    _highlight_match,
    _merged_tool_env,
    _merged_tool_extra_args,
    _models_by_provider,
    _parse_opencode_providers,
    _slash_filter,
)

# `test_routing` reaches for ``aimux.shlex.split`` — preserve the
# convenience re-export the single-file module used to give.
import shlex  # noqa: E402,F401
