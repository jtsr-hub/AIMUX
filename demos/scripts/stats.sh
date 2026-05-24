#!/usr/bin/env bash
# Stats demo — ~20 seconds.
#
# Shows the table the README leads with: per-mode savings, baseline vs
# actual cost, total runs. Assumes 5-10 real runs have already happened
# in .aimux/sessions/plans.jsonl. If you don't have those locally, run
# the hero demo a few times first.

set -euo pipefail

clear
cat <<'EOF'
# aimux stats — multi-mode savings, baseline-vs-actual cost per run.

EOF
sleep 1.0

aimux stats
sleep 2.0

cat <<'EOF'

# Same data, narrower window:

EOF
sleep 0.8
aimux stats --days 7 2>/dev/null || true
