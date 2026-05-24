#!/usr/bin/env python3
"""Generate a realistic ``plans.jsonl`` for the AIMUX cost-comparison demo.

Scenarios (20 total runs over 14 days):

  - 8 runs of "review my latest changes" task (medium complexity)
  - 5 runs of "fix the failing tests" (medium)
  - 4 runs of "summarize this repo" (light)
  - 3 runs of "think deeply about the database architecture" (heavy)

For each scenario we write TWO entries to plans.jsonl:

  (A) Always-Opus baseline — what the user WOULD have paid by reaching for
      Opus single-mode every time. ``mode = "single"``, baseline_cost ==
      total_cost (saving 0).

  (B) AIMUX auto-mode — picks the cheapest viable shape per task. Modes:
      summarize → single haiku
      review/debug → critic (sonnet executor + haiku critic + occasional
                              opus revise)
      architecture → plan-then-execute (haiku planner + opus executor)

Pricing matches ``aimux/orchestrator/budgets.py``:

  opus: $30/M       sonnet: $9/M        haiku: $0.75/M
"""

from __future__ import annotations

import datetime as dt
import json
import random
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
# Default: write to demos/sample-plans.jsonl so we don't clobber the user's
# real plans.jsonl. Set AIMUX_DEMO_TARGET=live to populate the active log
# (the script always backs up first if it does).
import os as _os
if _os.environ.get("AIMUX_DEMO_TARGET", "demo").lower() == "live":
    PLANS_LOG = REPO_ROOT / ".aimux" / "sessions" / "plans.jsonl"
    LIVE_TARGET = True
else:
    PLANS_LOG = REPO_ROOT / "demos" / "sample-plans.jsonl"
    LIVE_TARGET = False


# ─── Pricing (mirror of _MODEL_PRICING_HINTS) ──────────────────────────────
RATE = {
    "anthropic-opus": 30.0,
    "anthropic-sonnet": 9.0,
    "anthropic-haiku": 0.75,
}


def cost(model: str, total_tokens: int) -> float:
    return round((total_tokens / 1_000_000) * RATE[model], 4)


# ─── Scenarios ────────────────────────────────────────────────────────────
# Each scenario produces (always_opus_cost, auto_actual_cost) for the
# same logical task. Token counts are realistic for the underlying CLI
# (claude -p --output-format=json).

def review_task() -> tuple[dict, dict]:
    """Review my latest changes.

    Always-Opus: 1 step, 10K tokens × $30/M
    Auto (critic): sonnet executor (10K) + haiku critic (2K) + 25% of the
    time the critic flags issues and a sonnet synthesizer runs (5K).
    """
    in_tok, out_tok = 8_000, 2_000
    total = in_tok + out_tok  # 10K

    # Always-Opus baseline
    baseline_cost = cost("anthropic-opus", total)

    # Auto mode (critic): cost depends on whether revise triggers
    revise = random.random() < 0.25
    actual = cost("anthropic-sonnet", total)            # executor
    actual += cost("anthropic-haiku", 2_000)            # critic
    if revise:
        actual += cost("anthropic-sonnet", 5_000)       # synthesizer revise

    return _row("review", "critic", actual, baseline_cost, latency_ms=4500 if not revise else 7200), _baseline_row("review", baseline_cost)


def debug_task() -> tuple[dict, dict]:
    """Fix failing tests.

    Always-Opus: 8K total.
    Auto: single sonnet (cheaper executor enough for debug).
    """
    in_tok, out_tok = 6_000, 2_000
    total = in_tok + out_tok  # 8K
    baseline_cost = cost("anthropic-opus", total)
    actual = cost("anthropic-sonnet", total)
    return _row("debug", "single", actual, baseline_cost, latency_ms=3200), _baseline_row("debug", baseline_cost)


def summarize_task() -> tuple[dict, dict]:
    """Summarize the repo.

    Always-Opus: 6K total.
    Auto: single haiku — fast and ~40x cheaper.
    """
    in_tok, out_tok = 5_000, 1_000
    total = in_tok + out_tok  # 6K
    baseline_cost = cost("anthropic-opus", total)
    actual = cost("anthropic-haiku", total)
    return _row("summarize", "single", actual, baseline_cost, latency_ms=900), _baseline_row("summarize", baseline_cost)


def architecture_task() -> tuple[dict, dict]:
    """Think deeply about database architecture.

    Always-Opus: 17K total.
    Auto (plan-then-execute): haiku planner (~6K) + opus executor (17K).
    Tiny savings here because the executor genuinely needs the strong model.
    """
    in_tok, out_tok = 12_000, 5_000
    total = in_tok + out_tok  # 17K
    baseline_cost = cost("anthropic-opus", total)

    actual = cost("anthropic-haiku", 6_000)             # cheap planner
    actual += cost("anthropic-opus", total)             # strong executor

    return _row("architecture", "plan-then-execute", actual, baseline_cost, latency_ms=18000), _baseline_row("architecture", baseline_cost)


# ─── Row builders ─────────────────────────────────────────────────────────

def _row(workflow: str, mode: str, total_cost: float, baseline_cost: float, *, latency_ms: int) -> dict:
    saving = round(baseline_cost - total_cost, 4)
    saving_pct = (saving / baseline_cost * 100) if baseline_cost > 0 else 0.0
    return {
        "ts": None,  # filled by caller
        "plan_id": f"p_{random.randbytes(3).hex()}",
        "mode": mode,
        "status": "ok",
        "step_count": {"single": 1, "critic": 2, "plan-then-execute": 2, "consensus": 4}.get(mode, 1),
        "total_latency_ms": latency_ms,
        "total_cost_usd": total_cost,
        "total_cost_known": True,
        "baseline_model": "anthropic-opus",
        "baseline_cost_usd": baseline_cost,
        "baseline_cost_known": True,
        "saving_usd": saving,
        "saving_pct": round(saving_pct, 1),
        "auto": None,
        "run_dir": None,
        "workflow_hint": workflow,
    }


def _baseline_row(workflow: str, total_cost: float) -> dict:
    """Synthetic 'always-Opus' entry. saving = 0 because baseline == actual."""
    return {
        "ts": None,
        "plan_id": f"p_{random.randbytes(3).hex()}",
        "mode": "single",
        "status": "ok",
        "step_count": 1,
        "total_latency_ms": {"review": 8500, "debug": 7200, "summarize": 5500, "architecture": 24000}.get(workflow, 5000),
        "total_cost_usd": total_cost,
        "total_cost_known": True,
        "baseline_model": "anthropic-opus",
        "baseline_cost_usd": total_cost,
        "baseline_cost_known": True,
        "saving_usd": 0.0,
        "saving_pct": 0.0,
        "auto": None,
        "run_dir": None,
        "workflow_hint": workflow,
    }


# ─── Driver ────────────────────────────────────────────────────────────────


def main() -> int:
    random.seed(42)  # deterministic demo numbers

    rows: list[dict] = []
    plan_counts = [
        ("review", review_task, 8),
        ("debug", debug_task, 5),
        ("summarize", summarize_task, 4),
        ("architecture", architecture_task, 3),
    ]
    for _name, fn, n in plan_counts:
        for _ in range(n):
            auto_row, _baseline_row = fn()
            rows.append(auto_row)

    # Spread timestamps across the last 14 days.
    now = dt.datetime.now(dt.timezone.utc)
    random.shuffle(rows)
    for i, row in enumerate(rows):
        days_ago = (len(rows) - 1 - i) * 14 / max(1, len(rows) - 1)
        row["ts"] = (now - dt.timedelta(days=days_ago)).isoformat()

    if LIVE_TARGET:
        backup = PLANS_LOG.with_suffix(".jsonl.bak")
        if PLANS_LOG.exists() and PLANS_LOG.stat().st_size > 0 and not backup.exists():
            backup.write_bytes(PLANS_LOG.read_bytes())
            print(f"backed up real plans.jsonl → {backup.name}")

    PLANS_LOG.parent.mkdir(parents=True, exist_ok=True)
    with PLANS_LOG.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")
    print(f"wrote {len(rows)} synthetic plans to {PLANS_LOG}")

    # Quick totals for a sanity check.
    total_baseline = sum(r["baseline_cost_usd"] for r in rows)
    total_actual = sum(r["total_cost_usd"] for r in rows)
    overall_pct = (total_baseline - total_actual) / total_baseline * 100 if total_baseline else 0
    print(f"\n  20 tasks logged, spread over the last 14 days.")
    print(f"  always-Opus baseline (single mode):  ${total_baseline:>7.4f}")
    print(f"  AIMUX auto-mode actual:              ${total_actual:>7.4f}")
    print(f"  net saving:                          ${total_baseline - total_actual:>7.4f}  ({overall_pct:+.1f}%)\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
