"""Typed records shared across the AIMUX subsystems.

This module only defines data shapes and pure helpers — it must not import
from the rest of the package to keep dependency direction clean. Behavior
that operates on these records lives in the modules that own each concern
(routing, cooldowns, launchers, etc.).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

__all__ = [
    "FailureType",
    "Route",
    "ModelProfile",
    "ScoredModel",
    "RoutingRequest",
    "RoutingDecision",
    "FailureInfo",
    "CooldownRecord",
    "RoutingAttempt",
    "RefinementResult",
    "ContextBundle",
    "ToolLaunchSpec",
    "ExecutionStep",
    "StepResult",
    "ExecutionPlan",
    "PlanResult",
]


class FailureType(str, Enum):
    CONTEXT_TOO_LARGE = "context_too_large"
    RATE_LIMIT = "rate_limit"
    QUOTA_EXCEEDED = "quota_exceeded"
    USAGE_LIMIT = "usage_limit"
    AUTH_ERROR = "auth_error"
    MODEL_UNAVAILABLE = "model_unavailable"
    INVALID_MODEL_NAME = "invalid_model_name"
    TOOL_NOT_FOUND = "tool_not_found"
    PERMISSION_DENIED = "permission_denied"
    USER_CANCELLED = "user_cancelled"
    UNKNOWN = "unknown"


@dataclass
class Route:
    workflow: str
    mode: str
    model_id: str
    provider: str
    tool: str
    model_hint: str
    command: str
    required_capabilities: list[str]
    reason: list[str]
    tradeoff: dict[str, str]
    cheaper_alternative: str | None = None
    stronger_alternative: str | None = None
    fallbacks: list[str] | None = None
    score: float = 0.0
    display_name: str = ""
    cli_model_arg_value: str | None = None
    family: str = ""
    validated: bool = False


@dataclass
class ModelProfile:
    id: str
    provider: str
    tool: str
    enabled: bool = True
    capabilities: dict[str, float] = field(default_factory=dict)
    cost_tier: str = "medium"
    latency_tier: str = "medium"
    context_window: int = 128_000
    priority: int = 50
    supports_interactive: bool = True
    cooldown_scope: str = "provider"
    command: str | None = None
    strengths: list[str] = field(default_factory=list)
    weaknesses: list[str] = field(default_factory=list)
    display_name: str = ""
    family: str = ""
    cli_model_arg_value: str | None = None
    cli_model_arg_value_set: bool = False
    tool_model_id: str | None = None
    internal_aliases: list[str] = field(default_factory=list)
    validated: bool = False
    source: str = "config"

    @property
    def speed_tier(self) -> str:
        if self.latency_tier == "fast":
            return "high"
        if self.latency_tier == "slow":
            return "low"
        return "medium"

    @property
    def context_tier(self) -> str:
        if self.context_window >= 200_000:
            return "high"
        if self.context_window >= 64_000:
            return "medium"
        return "low"


@dataclass
class ScoredModel:
    model: ModelProfile
    score: float
    capability_score: float
    quality_score: float
    matched_capabilities: list[str]
    reasons: list[str]


@dataclass
class RoutingRequest:
    workflow: str
    routing_mode: str = "balanced"
    context_token_estimate: int = 0
    model_override: str | None = None
    provider_override: str | None = None
    excluded_models: set[str] = field(default_factory=set)
    excluded_providers: set[str] = field(default_factory=set)
    excluded_tools: set[str] = field(default_factory=set)


@dataclass
class RoutingDecision:
    primary: ScoredModel
    fallbacks: list[ScoredModel]
    ranked_candidates: list[ScoredModel]
    reasons: list[str]
    forced: bool = False


@dataclass
class FailureInfo:
    failure_type: FailureType
    exit_code: int | None = None
    message_excerpt: str = ""
    raw_message: str = ""
    reset_at: dt.datetime | None = None


@dataclass
class CooldownRecord:
    scope: str
    key: str
    reason: str
    started_at: str
    until: str
    source_model: str
    message_excerpt: str


@dataclass
class RoutingAttempt:
    attempt_number: int
    model_id: str
    provider: str
    tool: str
    score: float
    started_at: str
    ended_at: str | None = None
    exit_code: int | None = None
    failure_type: str | None = None
    failure_message_excerpt: str = ""
    cooldown_applied: dict[str, Any] | None = None
    fallback_reason: str = ""
    command: str = ""


@dataclass
class RefinementResult:
    raw_input: str
    workflow_guess: str
    effective_task: str
    refined_prompt: str
    used_refined: bool
    mode: str
    refiner_model_id: str | None
    refiner_provider: str | None
    method: str
    failure: str | None = None


@dataclass
class ContextBundle:
    labels: list[str]
    text: str
    diagnostics: str = ""
    truncated: bool = False


@dataclass
class ToolLaunchSpec:
    tool_id: str
    command: str
    argv: list[str]
    env: dict[str, str]
    cwd: Path
    prompt_handoff_mode: str
    prompt_text: str
    prompt_file_path: Path | None
    model_id: str
    provider: str
    run_id: str
    paste_delay_ms: int = 500
    submit_after_paste: bool = True
    prompt_injected: bool = False
    submit_newline_sent: bool = False
    cli_model_arg_value: str | None = None
    display_model_name: str = ""

    def redact_for_logs(self) -> str:
        # Lazy import keeps `aimux.types` free of cross-package dependencies.
        from aimux._monolith import redact_command  # noqa: PLC0415

        redacted = [
            "[prompt redacted]" if item == self.prompt_text and self.prompt_text else item
            for item in self.argv
        ]
        return redact_command(redacted)


# ───────────────────────────────────────────────────────── execution plan ─
@dataclass
class ExecutionStep:
    """One node in an execution plan. Phase 1 only uses role='executor'."""

    role: str                                  # one of STEP_ROLES
    step_id: str                               # short id, e.g. "s_01"
    inputs: dict[str, Any] = field(default_factory=dict)  # what the runner feeds in
    model_id: str | None = None                # forced model for this step (overrides router)
    preferred_models: list[str] = field(default_factory=list)
    fallback_models: list[str] = field(default_factory=list)
    output_format: str | None = None           # e.g. "json" for critic; None = free text
    max_tokens: int | None = None              # budget hint passed to the adapter
    prompt_template: str | None = None         # builtin name or path to .md
    timeout_seconds: int = 120


@dataclass
class StepResult:
    """What one executed step produced."""

    step_id: str
    role: str
    status: str                                # "ok" | "failed" | "skipped" | "fallback"
    model: str | None = None                   # the model that actually ran
    provider: str | None = None
    output: str = ""                           # textual output (response or captured stdout)
    parsed: Any = None                         # parsed JSON for structured outputs (critic)
    latency_ms: int = 0
    tokens_prompt: int = 0                     # filled in phase 4
    tokens_completion: int = 0
    cost_usd: float = 0.0
    cost_known: bool = False
    error: str | None = None
    run_dir: Path | None = None                # per-step subdir under runs/<ts>/steps/


@dataclass
class ExecutionPlan:
    """A small DAG (today: linear, sometimes parallel fan-out) of steps."""

    plan_id: str                               # short id, e.g. "p_a1b2c3"
    orchestration_mode: str                    # one of ORCHESTRATION_MODES
    steps: list[ExecutionStep] = field(default_factory=list)
    raw_input: str = ""                        # the user task as typed
    workflow: str = ""                         # classified workflow (review/debug/...)
    refined_prompt: str = ""                   # populated once globally by the refinement layer
    parallel_groups: list[list[str]] = field(default_factory=list)  # phase 2: step_ids that run together

    def first_step_id(self) -> str:
        return self.steps[0].step_id if self.steps else ""


@dataclass
class PlanResult:
    """Aggregate result of executing a plan."""

    plan_id: str
    orchestration_mode: str
    status: str                                # "ok" | "failed" | "aborted"
    steps: list[StepResult] = field(default_factory=list)
    final_output: str = ""                     # what the user ultimately sees / what is logged
    total_latency_ms: int = 0
    total_cost_usd: float = 0.0
    error: str | None = None


def _new_plan_id() -> str:
    """6-char hex id for an execution plan."""
    import uuid

    return "p_" + uuid.uuid4().hex[:6]


def _new_step_id(index: int) -> str:
    return f"s_{index:02d}"
