#!/usr/bin/env bash
# AIMUX one-line installer.
#
# Run from the repo root:
#
#   ./install.sh           # default: creates .venv, installs deps, symlinks bin/aimux
#   ./install.sh --no-link # skip the ~/.local/bin/aimux symlink
#
# After this finishes, `aimux` is on your PATH (when ~/.local/bin is). The
# script never reads or writes credentials; it only installs the Python
# package and verifies that claude/opencode are available.

set -euo pipefail

PYTHON="${AIMUX_PYTHON:-python3}"
LINK=1
for arg in "$@"; do
    case "$arg" in
        --no-link) LINK=0 ;;
        -h|--help)
            echo "Usage: ./install.sh [--no-link]"
            echo ""
            echo "  --no-link   Skip the ~/.local/bin/aimux symlink."
            echo ""
            echo "Environment overrides:"
            echo "  AIMUX_PYTHON   Python interpreter (default: python3)"
            exit 0
            ;;
        *)
            echo "install.sh: unknown argument $arg" >&2
            exit 2
            ;;
    esac
done

REPO_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
cd "$REPO_DIR"

step() { printf '\n\033[1;36m▸ %s\033[0m\n' "$1"; }
note() { printf '  \033[2;37m%s\033[0m\n' "$1"; }
warn() { printf '\033[1;33m!\033[0m %s\n' "$1"; }
fail() { printf '\033[1;31m✗\033[0m %s\n' "$1" >&2; exit 1; }
ok()   { printf '\033[1;32m✓\033[0m %s\n' "$1"; }

# ─── 1. Python ──────────────────────────────────────────────────────────
step "Checking Python"
if ! command -v "$PYTHON" >/dev/null 2>&1; then
    fail "Python 3.10+ is required but '$PYTHON' was not found.
Install Python (https://www.python.org/downloads/) or set AIMUX_PYTHON=/path/to/python3 and re-run."
fi
PY_VERSION=$("$PYTHON" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
PY_MAJOR=${PY_VERSION%%.*}
PY_MINOR=${PY_VERSION##*.}
if [ "$PY_MAJOR" -lt 3 ] || { [ "$PY_MAJOR" -eq 3 ] && [ "$PY_MINOR" -lt 10 ]; }; then
    fail "AIMUX needs Python >= 3.10. Found $PY_VERSION via $($PYTHON -c 'import sys; print(sys.executable)')."
fi
ok "Python $PY_VERSION ($(command -v "$PYTHON"))"

# ─── 2. Virtualenv ──────────────────────────────────────────────────────
step "Setting up virtualenv (.venv)"
if [ ! -d .venv ] || [ ! -x .venv/bin/python ] && [ ! -x .venv/bin/python3 ]; then
    rm -rf .venv 2>/dev/null || true
    "$PYTHON" -m venv .venv
    note "Created .venv"
else
    note "Re-using existing .venv"
fi
VENV_PY=".venv/bin/python3"
if [ ! -x "$VENV_PY" ]; then
    VENV_PY=".venv/bin/python"
fi
if [ ! -x "$VENV_PY" ]; then
    fail ".venv exists but has no python executable. Delete .venv and re-run ./install.sh."
fi
ok ".venv ready ($VENV_PY)"

# ─── 3. Dependencies ────────────────────────────────────────────────────
step "Installing dependencies"
"$VENV_PY" -m pip install --upgrade pip --quiet
"$VENV_PY" -m pip install -r requirements.txt --quiet
"$VENV_PY" -m pip install -e . --quiet
ok "PyYAML, rich, textual installed; aimux installed in editable mode"

# ─── 4. Upstream CLI sanity ─────────────────────────────────────────────
step "Checking upstream CLIs"
have_claude=0; have_opencode=0
if command -v claude >/dev/null 2>&1; then
    ok "claude detected: $(claude --version 2>&1 | head -n1)"
    have_claude=1
else
    warn "claude CLI not detected. Install it from https://docs.claude.com/en/docs/claude-code/getting-started"
fi
if command -v opencode >/dev/null 2>&1; then
    ok "opencode detected: $(opencode --version 2>&1 | head -n1)"
    have_opencode=1
else
    warn "opencode CLI not detected. Install it from https://opencode.ai/ (optional — AIMUX runs lite-mode with only claude)"
fi
if [ "$have_claude" -eq 0 ] && [ "$have_opencode" -eq 0 ]; then
    warn "No upstream CLI detected. AIMUX is installed but can't route anywhere yet."
    warn "Install at least one and re-run \`aimux\` to bootstrap config."
fi

# ─── 5. Global symlink ──────────────────────────────────────────────────
if [ "$LINK" -eq 1 ]; then
    step "Creating ~/.local/bin/aimux symlink"
    mkdir -p "$HOME/.local/bin"
    TARGET="$HOME/.local/bin/aimux"
    if [ -e "$TARGET" ] || [ -L "$TARGET" ]; then
        if [ "$(readlink -f -- "$TARGET" 2>/dev/null)" = "$REPO_DIR/bin/aimux" ]; then
            ok "Symlink already points at this repo."
        else
            warn "$TARGET already exists and points elsewhere — not overwriting."
            warn "Move it aside and re-run ./install.sh, or use --no-link."
        fi
    else
        ln -s "$REPO_DIR/bin/aimux" "$TARGET"
        ok "Symlink created."
    fi
    case ":$PATH:" in
        *":$HOME/.local/bin:"*) ;;
        *) warn "~/.local/bin is not on your \$PATH. Add it to your shell rc to make \`aimux\` global." ;;
    esac
fi

# ─── 6. Smoke test ──────────────────────────────────────────────────────
step "Verifying installation"
if version_line=$("$REPO_DIR/bin/aimux" --version 2>&1); then
    ok "$version_line"
else
    fail "bin/aimux failed to run. Try './bin/aimux --version' to see the error."
fi

step "Next steps"
note "Run \`aimux doctor\` to verify upstream CLIs + config."
note "Run \`aimux\` to start the interactive prompt, or \`aimux \"review my latest changes\"\` for a one-shot task."
echo ""
