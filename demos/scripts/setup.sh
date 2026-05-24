#!/usr/bin/env bash
# Setup wizard demo — ~45 seconds.
#
# Unlike hero.sh and stats.sh, this one is NOT scripted: the setup wizard
# is a Textual TUI, and recording is more readable when a human drives it.
# The recommended keystroke sequence:
#
#   1. Land on the Auth tab (start screen).
#   2. ]  to go to Models tab. Scroll through 2-3 entries.
#   3. ]  to Discover. Press `d` to run discovery against the locally
#      authenticated CLIs. Wait for it to finish (~10s).
#   4. ]  to Tools. Show the per-tool launch overrides.
#   5. ]  to Routing. Show the cooldown durations + provider preference.
#   6. ]  to Diag. Show the green ✓ rows.
#   7. q to quit.
#
# Total elapsed time should be ~45s with deliberate pauses for the viewer.

set -euo pipefail

clear
cat <<'EOF'
# aimux setup — keyboard-driven Textual wizard (6 tabs).
#
# Tab navigation: ] / [
# Pane actions:  a/e/d/t/r/i/l/o (footer always shows the current bindings)
# Exit:          q

EOF
sleep 2.0

aimux setup
