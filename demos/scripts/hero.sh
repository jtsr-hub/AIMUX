#!/usr/bin/env bash
# Hero demo — ~60 seconds.
#
# Scenario: developer in a small repo types "review my latest changes" via
# /mode auto. AIMUX classifies as `review`, recommends `critic` mode, the
# user approves, two cheap models run (executor + critic), synthesizer
# consolidates, and the final summary line shows the savings vs the
# baseline single-strong-model run.
#
# Drives `aimux` non-interactively via a here-doc on stdin. Use
# `asciinema rec ... --command "bash demos/scripts/hero.sh"`.

set -euo pipefail

# Defensive: cap cost so a misconfigured config can't blow through a
# subscription mid-recording.
export AIMUX_DEMO=1

# Sanity: run inside a small sample repo that ships with the project so
# the recording doesn't leak real repo names.
cd "$(dirname -- "$0")/../sample-repo"

# 1) Banner: show what we're about to do.
clear
cat <<'EOF'
# Hero demo: /mode auto end-to-end
#
# We'll type a vague-ish task ("review my latest changes"), let AIMUX
# classify it, see what it recommends, approve, and watch the multi-model
# orchestration run.

EOF
sleep 1.5

# 2) Inputs we'll feed into the interactive prompt.
#    Each line is one prompt-line. Empty/sleep lines space the demo out.
{
    sleep 1.0
    printf '%s\n' "/mode auto"
    sleep 1.0
    printf '%s\n' "review my latest changes"
    sleep 1.0
    # The recommender will print its proposed plan and wait for y/N.
    printf '%s\n' "y"
    sleep 1.0
    printf '%s\n' "/exit"
} | aimux

# 3) After the multi-step run finishes, drop into `aimux stats` for the
#    savings line.
echo ""
echo "---"
echo "# What did this cost?"
sleep 1.0
aimux stats | tail -n 18
