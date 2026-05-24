# Contributing to AIMUX

Thanks for the interest. AIMUX is a small Python project — keep it that way.

## Development setup

```bash
git clone https://github.com/jtsr-hub/AIMUX.git
cd AIMUX
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Run the test suite:

```bash
python -m unittest discover tests -v
```

There are no external test deps — just the standard library plus PyYAML and
rich/textual (which the runtime needs anyway).

Run from the repo without installing:

```bash
./bin/aimux              # interactive
./bin/aimux --version    # one-shot
./bin/aimux --dry-run "review my latest changes"
```

## Package layout

The historical single-file `aimux.py` has been split into a proper package.
A thin `_monolith.py` still holds the pieces that haven't been extracted yet
— treat it as the "everything else" bucket and pull things out incrementally.

```
aimux/
  __init__.py          # public API surface (re-exports for backwards-compat)
  __main__.py          # `python -m aimux` → cli.main()
  cli.py               # CLI entry point (currently delegates to _monolith.main)
  paths.py             # AIMUX_HOME, HISTORY_LOG, CONTEXTS_DIR, …
  constants.py         # ORCHESTRATION_MODES, WORKFLOWS, TIER_VALUE, …
  types.py             # all dataclasses + FailureType enum
  config/              # load_config / save_config / tool_runtime_config
    __init__.py
    bootstrap.py       # bootstrap_config_from_example, ensure_project_layout
    tools.py           # _merged_tool_env, tool_runtime_config, handoff_config
  workflow/            # classify / refine / gather context
    classifier.py
    refiner.py
    context.py
  models/              # registry + scoring + CLI name resolution
    registry.py
    scoring.py
    cli_name.py
    normalization.py   # form → config entry coercion
  cooldowns/           # CooldownManager + failure classification
    manager.py
    failures.py
  routing/             # build request → rank candidates → next on failure
    decision.py
  prompts.py           # load_prompt_template, render_prompt
  project/             # per-project context file (init/append/read)
    context.py
  rendering/           # TerminalRenderer + Rich/ANSI/style tables
    renderer.py
    style.py
  telemetry/           # per-run files + session log
    runs.py
    sessions.py
  launchers/           # PTY + one-shot model invocation
    pty.py
    oneshot.py
  auth/                # /auth wrappers over claude/opencode
    wrappers.py
  _monolith.py         # everything not yet extracted (setup wizard, TUI app,
                       # orchestrator modes, route/continuation, stats, …)
```

The package layout is **incomplete by design**. A second pass will extract:

- `orchestrator/` — `run_plan`, `_run_plan_then_execute`, `_run_critic`,
  `_run_consensus`, `recommender`, `budgets`, `modes/`. These still live in
  `_monolith` because they couple to TerminalRenderer + the not-yet-extracted
  launcher route layer.
- `launchers/route.py` and `launchers/continuation.py` — `run_route`,
  `build_launch_spec`, `launch_continuation`, `follow_up_loop`.
- `tui/` — `show_splash`, `smart_input`, `AimuxApp`, `interactive_loop`,
  `_dispatch_line`.
- `tui/setup/` — the 1173-line `setup_wizard` and its nested screens
  (`SetupApp`, `SetupScreen`, `ConfirmModal`, `_FormBase`) split by tab
  (auth/models/discover/tools/routing/diag).
- `models/discovery.py`, `models/judge.py`, `models/doctor.py` — the model
  discovery + LLM-as-judge + picker UI. They were left in `_monolith` because
  they depend on TerminalRenderer + `run_one_shot_model`.
- `commands/help.py`, `commands/config_edit.py` — slash-command handlers.
- `telemetry/stats.py` — `print_stats`, `print_history`, `print_last`,
  `print_transcript`, `print_why`, etc.

The contract is: nothing imports out of `aimux._monolith` in production code
beyond the documented re-export shim. Tests may patch
`aimux._monolith.<name>` because some monkey-patched constants
(`HISTORY_LOG`, `PROJECT_ROOT`, `analyze_project_for_init`) live there.

## Where to start

- **Routing logic**: `aimux/models/scoring.py`, `aimux/routing/decision.py`,
  `aimux/cooldowns/manager.py`.
- **Failure parsing** (where upstream CLIs surface bugs): `aimux/cooldowns/failures.py`.
- **A new tool adapter**: `aimux/config/tools.py` for the runtime config,
  then wire it through `aimux/launchers/oneshot.py` and `aimux/launchers/pty.py`.
- **TUI/UX improvements**: still in `_monolith` until the `tui/` extraction
  lands.

## What we look for

- **Small, focused changes.** A PR that touches one concern is easier to
  review.
- **Tests for parser-style code.** Anything that parses CLI output
  (`opencode models`, `opencode providers`, `claude auth status`) must have
  unit tests covering at least one realistic and one degenerate input.
- **No new runtime dependencies** without discussion. AIMUX is intentionally
  small.
- **Don't read or write credentials.** Auth lives inside the upstream tools
  (`claude`, `opencode`); AIMUX never touches token files. PRs that add
  credential handling will be rejected.

## What we won't merge

- New shell-out targets without parsing fallback.
- Code that assumes a specific Python version newer than 3.10.
- Vendor lock-in (assuming a single provider) in core routing.
- Files containing API keys, tokens, OAuth secrets, or production endpoints
  — even in tests.

## Filing issues

- Bugs: include the AIMUX version (`aimux --version`), the failing command,
  the relevant section of `.aimux/runs/<latest>/route.json` if applicable,
  and what you expected.
- Feature requests: describe the workflow it enables. "Add X" without a use
  case will likely be closed.

## Security

If you find a security issue (token leakage, command injection, sandbox
escape), please email rather than opening a public issue. See
[SECURITY.md](SECURITY.md).
