# Support

AIMUX is alpha software. Please include enough context for routing, parser, and launcher issues to be reproducible.

## Before Opening An Issue

Run:

```bash
aimux doctor
aimux doctor --recent-failures
```

Check the latest run folder under `.aimux/runs/` for:

- `run.json`
- `routing_attempts.json`
- `transcript.log`
- `command.txt`

## Where To Ask

- Bugs: https://github.com/jtsr-hub/AIMUX/issues/new?template=bug_report.md
- Feature requests: https://github.com/jtsr-hub/AIMUX/issues/new?template=feature_request.md
- Security issues: see `SECURITY.md`

## Do Not Share

- API keys
- OAuth tokens
- Provider credential files
- Private repository names
- Sensitive transcripts
- `.env` contents
