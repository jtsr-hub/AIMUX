# Demos

Short asciinema demos for launch material. Some rendered gifs may be missing
in alpha releases until a maintainer records them in a real terminal.

| File | Length | What it shows |
|---|---|---|
| `comparison.cast` / `comparison.gif` | ≤60s | `/mode auto` end-to-end: recommender → approval → execution → savings. |
| `stats.cast` / `stats.gif` | ≤20s | `aimux stats` after 5–10 accumulated runs. |
| `setup.cast` / `setup.gif` | ≤45s | `aimux setup` navigating all 6 tabs. |

## Recording

These need a real terminal — they're not built in CI. The repo only ships
the **scripts** (`scripts/*.sh`) that drive the demos with deterministic
inputs; the recording is something a maintainer does once per release.

Before recording:

1. Set a per-plan cost cap so a misbehaving run can't burn through your
   subscription mid-recording:
   ```yaml
   # .aimux/config.yaml
   cost:
     max_cost_usd_per_plan: 0.20
   ```
2. Use a clean terminal (e.g. `kitty -o background_opacity=1.0`),
   font Iosevka or JetBrains Mono, dark theme. Resolution ~120x32.
3. Make sure `claude` and `opencode` are authenticated — the demos use
   real models.
4. Pick cheap models where the demo doesn't require otherwise (Claude
   Haiku, GPT-4o-mini). The `hero` script intentionally uses one strong
   step to show the auto-router promoting to a stronger model.

To record:

```bash
# Hero demo
asciinema rec demos/hero.cast \
  --command "bash demos/scripts/hero.sh" \
  --idle-time-limit 1.5 \
  --rows 32 --cols 120

# Stats demo
asciinema rec demos/stats.cast \
  --command "bash demos/scripts/stats.sh" \
  --idle-time-limit 1.0 \
  --rows 32 --cols 120

# Setup demo (Textual TUI — record live, no script)
asciinema rec demos/setup.cast --rows 32 --cols 120
# then: run `aimux setup`, navigate auth → models → discover → tools → routing → diag, exit
```

To render to gif:

```bash
agg --speed 1.5 --font-size 14 demos/comparison.cast docs/images/comparison.gif
agg --speed 1.5 --font-size 14 demos/stats.cast docs/images/stats.gif
agg --speed 1.5 --font-size 14 demos/setup.cast docs/images/setup.gif
```

Target gif sizes: <2 MB each. If you go over, drop `--font-size` or
`--speed`, or trim the cast file (asciinema cast is just JSON lines).

For the alpha README, `docs/images/comparison.gif` is used as the demo media.

## Redaction

**Before committing**, open each `.cast` in an editor and:

1. Strip absolute paths like `/Users/<you>/…` or `/home/<you>/…`. The
   recordings should look like they happened in a generic `~/projects/<repo>`.
2. Remove any private repo names. The `hero` script intentionally uses
   `demos/sample-repo/` (a tiny static repo committed under `demos/`).
3. Scan for anything that looks like a key, token, or email.

If you can't redact a cast cleanly, re-record. Don't ship anything that
embeds real secrets.

The committed `.cast` files are the source of truth; gifs are generated
artifacts and rebuildable from them.
