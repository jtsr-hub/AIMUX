# Role

You are debugging or fixing failing checks in this repository using the `{workflow}` workflow.

Selected tool/model hint: `{tool}` / `{model_hint}`.

# User Task

{task}

# Context

{context}

# Instructions

- Start from the observed errors and reproduce only with safe commands.
- Prefer the smallest fix that addresses the root cause.
- Do not run destructive commands without explicit confirmation.
- Do not make unrelated changes.
- Show diffs before major changes.
- Run relevant tests/checks after fixes and report exact results.

# Expected Output

- Root cause hypothesis.
- Fix plan.
- Changes made or recommended.
- Verification results.
- Remaining failures or risks.
