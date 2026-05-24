"""Cooldown state + CLI failure classification.

Two halves:

- :mod:`aimux.cooldowns.manager` — persistent CooldownManager that knows when
  a model/provider should be skipped because of a recent failure.
- :mod:`aimux.cooldowns.failures` — turn ``(exit_code, output)`` from a
  launched CLI into a structured :class:`FailureInfo` the rest of the router
  can act on.
"""

from __future__ import annotations

from aimux.cooldowns.failures import (
    _seconds_for_unit,
    classify_failure,
    failure_allows_retry,
    normalize_tool_output_for_failure,
    parse_reset_time,
    read_output_excerpt,
)
from aimux.cooldowns.manager import CooldownManager, parse_iso_datetime, utc_now

__all__ = [
    "_seconds_for_unit",
    "CooldownManager",
    "classify_failure",
    "failure_allows_retry",
    "normalize_tool_output_for_failure",
    "parse_iso_datetime",
    "parse_reset_time",
    "read_output_excerpt",
    "utc_now",
]
