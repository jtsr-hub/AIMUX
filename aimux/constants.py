"""Literal constants shared across AIMUX subsystems.

Anything textual or numeric that influences routing/scoring/UX defaults goes
here. Behavior that consumes them lives elsewhere.
"""

from __future__ import annotations

# Project context markers (used by ``aimux init`` and the activity log).
CONTEXT_ACTIVITY_MARKER = "## Recent Activity (auto-updated by aimux — do not edit manually)"
CONTEXT_MAX_ENTRIES = 20

# Hard caps so a runaway repo or diagnostic can't blow up the prompt.
MAX_CONTEXT_CHARS = 45_000
MAX_COMMAND_OUTPUT_CHARS = 18_000
TREE_MAX_ENTRIES = 250

# Workflow + mode + refinement vocabulary.
WORKFLOWS = ("plan", "implement", "review", "debug", "architecture", "summarize")
MODES = ("auto", "cheap", "balanced", "strong")
REFINEMENT_MODES = ("off", "preview", "auto", "strict")

# Orchestration modes and step roles for the execution-plan pipeline.
ORCHESTRATION_MODES = ("single", "plan-then-execute", "critic", "consensus", "auto")
ORCHESTRATION_DEFAULT = "auto"
# Phase 2 implements single + plan-then-execute + critic + consensus.
# `auto` falls back to single when the recommender is unavailable.
ORCHESTRATION_IMPLEMENTED: tuple[str, ...] = ("single", "plan-then-execute", "critic", "consensus")

STEP_ROLES = ("planner", "executor", "critic", "synthesizer", "context_validator", "security_reviewer")

# Scoring helpers.
TIER_VALUE = {"low": 1, "medium": 2, "high": 3, "very_high": 4}
LATENCY_PENALTY = {"fast": 0.0, "medium": 0.25, "slow": 0.75}
COST_PENALTIES = {
    "cheap": {"low": 0.0, "medium": 2.0, "high": 5.0},
    "balanced": {"low": 0.0, "medium": 1.0, "high": 3.0},
    "strong": {"low": 0.0, "medium": 0.0, "high": 0.5},
    "auto": {"low": 0.0, "medium": 1.0, "high": 3.0},
}
WORKFLOW_CAPABILITY_WEIGHTS = {
    "review": {"review": 0.35, "coding": 0.20, "reasoning": 0.20, "debugging": 0.15, "tool_use": 0.10},
    "debug": {"debugging": 0.35, "reasoning": 0.25, "coding": 0.25, "tool_use": 0.15},
    "debugging": {"debugging": 0.35, "reasoning": 0.25, "coding": 0.25, "tool_use": 0.15},
    "architecture": {"architecture": 0.40, "reasoning": 0.35, "long_context": 0.15, "summarization": 0.10},
    "implement": {"coding": 0.35, "tool_use": 0.25, "debugging": 0.20, "reasoning": 0.20},
    "implementation": {"coding": 0.35, "tool_use": 0.25, "debugging": 0.20, "reasoning": 0.20},
    "summarize": {"summarization": 0.40, "long_context": 0.30, "reasoning": 0.15, "coding": 0.15},
    "summarization": {"summarization": 0.40, "long_context": 0.30, "reasoning": 0.15, "coding": 0.15},
    "optimization": {"reasoning": 0.30, "coding": 0.25, "debugging": 0.20, "architecture": 0.15, "tool_use": 0.10},
    "plan": {"reasoning": 0.35, "architecture": 0.25, "summarization": 0.20, "long_context": 0.20},
    "planning": {"reasoning": 0.35, "architecture": 0.25, "summarization": 0.20, "long_context": 0.20},
    "research": {"reasoning": 0.35, "summarization": 0.25, "long_context": 0.25, "architecture": 0.15},
}

__all__ = [
    "CONTEXT_ACTIVITY_MARKER",
    "CONTEXT_MAX_ENTRIES",
    "MAX_CONTEXT_CHARS",
    "MAX_COMMAND_OUTPUT_CHARS",
    "TREE_MAX_ENTRIES",
    "WORKFLOWS",
    "MODES",
    "REFINEMENT_MODES",
    "ORCHESTRATION_MODES",
    "ORCHESTRATION_DEFAULT",
    "ORCHESTRATION_IMPLEMENTED",
    "STEP_ROLES",
    "TIER_VALUE",
    "LATENCY_PENALTY",
    "COST_PENALTIES",
    "WORKFLOW_CAPABILITY_WEIGHTS",
]
