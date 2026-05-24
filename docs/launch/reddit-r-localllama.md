# Reddit — r/LocalLLaMA

**Title** (≤300 chars):

```
AIMUX — terminal AI router that mixes cloud + local models (Ollama via opencode), with transparent per-step cost
```

**Body**:

```text
r/LocalLLaMA isn't really the right place for "I built a thing for
Claude". This is the slightly different angle: AIMUX routes across
multiple terminal AI CLIs, and `opencode` already speaks Ollama, so you
can drop local models into the same orchestration plan as cloud ones.

What that buys you:

- Use a local model (qwen2.5-coder, deepseek-coder, llama 3.1 70b — whatever
  you've got running) as the cheap planner / critic / synthesizer step,
  and reserve Claude or GPT for the executor step that actually edits
  files. The router scores them all together: a strong local model with
  good "review" capability will beat a small cloud model on cost, even if
  it loses on raw speed.

- Cost transparency that ACTUALLY accounts for the local model being free
  (well, ~free if you don't count electricity). `aimux stats` records a
  $0.00 cost line for local-model steps and the baseline-vs-actual line
  reflects that.

- Cooldowns when a cloud provider rate-limits you don't take down the local
  models. The router keeps routing to whatever's still available.

The wrapper never makes API calls itself — it shells out to `claude` /
`opencode` and forwards through a real PTY. Auth, including OAuth, stays
inside those tools. Local model setup goes through `opencode auth` for
Ollama / LM Studio / whatever you've got configured.

Tech: Python 3.10+, no service deps, MIT, Linux / macOS / WSL.

`git clone` → `./install.sh` → `aimux`.

GitHub: <link>

Things I'd genuinely love feedback on:

1. Adapter for `aider --no-auto-commit` would let plan-then-execute use
   aider as the executor. Anyone interested in that?
2. The router's capability vector is hand-tuned per model right now. An
   LLM-as-judge pass exists (`/models judge`) but I'd love a community
   spreadsheet of "this model scores X for capability Y" so we don't all
   redo the work.
3. Better Ollama detection (right now AIMUX relies on opencode's view of
   it). A native Ollama adapter would let people skip opencode entirely.
```

## Notes

- r/LocalLLaMA crowd cares about: privacy, costs, capability comparisons,
  benchmarks, and being able to swap in their own models. Lead with those.
- Don't oversell — admit upfront what's NOT supported (native Ollama,
  aider adapter). It builds credibility.
- If someone asks "why not just OpenWebUI / TextGenWebUI" — clarify this
  is for CODING workflows, not chat. AIMUX won't help you roleplay with
  a 13b model.
