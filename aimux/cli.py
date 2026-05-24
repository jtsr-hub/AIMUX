"""CLI entrypoint: argparse + dispatch."""

from __future__ import annotations

import argparse
import signal
import sys
from pathlib import Path

from aimux import _monolith as _mono
from aimux.auth import _run_inherit
from aimux.config import ensure_project_layout
from aimux.constants import MODES, ORCHESTRATION_DEFAULT, ORCHESTRATION_MODES
from aimux.project import init_project_context


def main() -> int:
    parser = argparse.ArgumentParser(description="AIMUX — A terminal-native AI multiplexer for developer workflows")
    parser.add_argument("--version", action="version", version=f"aimux {_mono.__version__}")
    parser.add_argument("task", nargs="*", help="Optional task to route immediately (or 'init' to scaffold per-project context)")
    parser.add_argument("--dry-run", action="store_true", help="Prepare route and prompt without launching")
    # --mode now means orchestration pattern (single/critic/consensus/...).
    # Back-compat: a routing-mode value (cheap/balanced/strong) is accepted and
    # silently redirected to --routing with a one-line note. Phase 1 only
    # implements the `single` orchestration mode; others warn and fall back.
    parser.add_argument(
        "--mode",
        choices=sorted(set(ORCHESTRATION_MODES) | set(MODES)),
        help="Orchestration: " + "|".join(ORCHESTRATION_MODES) + "  ('auto' classifies + recommends + asks)",
    )
    parser.add_argument(
        "--routing",
        choices=MODES,
        help="Routing strategy: " + "|".join(MODES) + " (replaces the old meaning of --mode)",
    )
    parser.add_argument("--provider", help="Prefer a provider for this run, without hard-locking fallback")
    parser.add_argument("--no-tui", action="store_true", help="Skip the Textual chrome — use raw terminal mode (better streaming visibility)")
    parser.add_argument("--model", help="Force a model for this run, while still respecting cooldown/fallback safety")
    parser.add_argument("--refine", choices=("on", "off", "preview", "auto", "strict"), help="Prompt refinement mode for this run")
    parser.add_argument("-y", "--yes", action="store_true", help="Auto-approve --mode=auto recommendations (CI/scripts).")
    parser.add_argument("--analyze", action="store_true", help="(with `init` subcommand) Also analyze the repo to fill the Project Overview")
    parser.add_argument("--cwd", help="Operate on this directory instead of the current working directory")
    parser.add_argument(
        "--recent-failures",
        action="store_true",
        help="(with `doctor` subcommand) Show the last 10 parse/exec failures with cause",
    )
    args = parser.parse_args()

    # Disambiguate --mode: legacy routing values redirect into --routing.
    orchestration_arg: str | None = None
    routing_arg: str | None = args.routing
    if args.mode:
        if args.mode in MODES and args.mode not in ORCHESTRATION_MODES:
            if routing_arg is None:
                routing_arg = args.mode
                print(f"aimux: --mode {args.mode} is now --routing {args.mode} (still works for now).", file=sys.stderr)
        elif args.mode in ORCHESTRATION_MODES:
            orchestration_arg = args.mode
        elif args.mode == "auto":
            # auto exists in both spaces; prefer orchestration only if --routing is set.
            if routing_arg is not None:
                orchestration_arg = "auto"
            else:
                routing_arg = "auto"

    if args.cwd:
        target = Path(args.cwd).expanduser().resolve()
        if not target.is_dir():
            print(f"--cwd: not a directory: {target}", file=sys.stderr)
            return 2
        _mono.set_project_root(target)

    signal.signal(signal.SIGINT, signal.default_int_handler)
    ensure_project_layout()
    refinement_mode = "auto" if args.refine == "on" else args.refine
    if args.task and args.task[0] == "stats":
        from aimux.telemetry.stats import print_stats  # noqa: E402
        print_stats()
        return 0
    if args.task and args.task[0] == "bootstrap":
        # Minimal first-run wizard. Picks one of:
        #   1) Login to Claude Code  → exec `claude` (interactive login)
        #   2) Login to OpenCode     → exec `opencode auth login`
        #   3) Full /setup wizard    → setup_wizard()
        #   4) Exit
        print()
        print("AIMUX — welcome.")
        print()
        print("No upstream CLI seems to be authenticated yet. Pick one:")
        print()
        print("  1) Login to Claude Code  (runs `claude` — follow its prompts)")
        print("  2) Login to OpenCode     (runs `opencode auth login`)")
        print("  3) Open the full setup wizard")
        print("  4) Exit")
        print()
        try:
            choice = input("Choice [1-4]: ").strip()
        except (EOFError, KeyboardInterrupt):
            return 0
        if choice == "1":
            return _run_inherit(["claude"])
        if choice == "2":
            return _run_inherit(["opencode", "auth", "login"])
        if choice == "3":
            from aimux.tui.setup import setup_wizard  # noqa: E402
            setup_wizard()
            return 0
        return 0
    if args.task and args.task[0] == "doctor":
        from aimux import doctor  # noqa: PLC0415

        if getattr(args, "recent_failures", False):
            failures = doctor.collect_recent_failures()
            if not failures:
                print("aimux doctor: no recent failures found in .aimux/runs/")
                return 0
            print(f"aimux doctor — last {len(failures)} failure(s):")
            for f in failures:
                print(
                    f"  • {f['run_id']}  [{f['source']}]  {f['cause']}  "
                    f"model={f.get('model')}  provider={f.get('provider')}"
                )
                if f.get("excerpt"):
                    print(f"    excerpt: {f['excerpt']}")
            return 0
        checks = doctor.run_environment_checks()
        bad = 0
        glyphs = {"ok": "✓", "warn": "!", "fail": "✗", "skip": "-"}
        for chk in checks:
            print(f"  {glyphs.get(chk.status, '?')} {chk.name}: {chk.detail}")
            if chk.hint:
                print(f"      → {chk.hint}")
            if chk.status == "fail":
                bad += 1
        return 1 if bad else 0
    if args.task and args.task[0] == "setup":
        from aimux.tui.setup import setup_wizard  # noqa: E402
        setup_wizard()
        return 0
    if args.task and args.task[0] == "init":
        analyze = bool(getattr(args, "analyze", False)) or ("--analyze" in args.task)
        if analyze:
            print("aimux init: scaffolding context and analyzing project (this can take 30-90s)...")
        path, created = init_project_context(analyze=analyze)
        if created:
            print(f"Created project context: {path}")
            if analyze:
                print("Project Overview was auto-filled from a project scan; edit the file to refine.")
            else:
                print("Tip: re-run with `aimux init --analyze` for an auto-filled Project Overview.")
        else:
            print(f"Project context already exists: {path}")
        return 0
    if args.task:
        from aimux.orchestrator import _build_single_step_plan, run_plan  # noqa: E402
        plan = _build_single_step_plan(" ".join(args.task))
        plan.orchestration_mode = orchestration_arg or ("single" if args.dry_run else ORCHESTRATION_DEFAULT)
        run_plan(
            plan,
            dry_run=args.dry_run,
            routing=routing_arg,
            preferred_provider=args.provider,
            refinement_mode=refinement_mode,
            model_override=args.model,
            auto_approve=args.yes,
        )
    else:
        from aimux.tui.app import interactive_loop  # noqa: E402
        interactive_loop(
            mode=routing_arg,
            preferred_provider=args.provider,
            refinement_mode=refinement_mode,
            model_override=args.model,
            orchestration=orchestration_arg or ORCHESTRATION_DEFAULT,
            auto_approve=args.yes,
            no_tui=args.no_tui,
        )
    return 0



__all__ = ["main"]
