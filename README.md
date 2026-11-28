# YouTube Clipper

Runs on a Mac mini, controlled from a web dashboard. Paste a YouTube video or livestream URL and it will:

1. download it (yt-dlp) with captions,
2. have **Claude Code** (`claude -p`) pick the best 20-60 s moments and write titles and descriptions,
3. cut the clips with ffmpeg (optionally 9:16 for Shorts),
4. wait for your approval on the dashboard (or auto-upload if you turn that on),
5. upload them with the **YouTube Data API v3**.

Everything is free: your own hardware, open-source tools, the free API quota, and your existing Claude subscription.

Two engines, picked in Settings:
- **Built-in pipeline**: the fixed steps above; Claude only picks moments.
- **Claude Code session**: a headless Claude Code session on your subscription runs each job with
  [openshorts](https://github.com/mutonby/openshorts) (Whisper captions, face-tracking 9:16) and our dashboard tools,
  then uploads approved clips. See [docs/CLAUDE_ENGINE.md](docs/CLAUDE_ENGINE.md).

## Docs
| Doc | What it covers |
|---|---|
| [docs/CLAUDE_ENGINE.md](docs/CLAUDE_ENGINE.md) | Claude Code engine: how sessions run, guardrails, installing openshorts |
| [docs/SETUP.md](docs/SETUP.md) | Install, Google Cloud OAuth, always-on service, remote access with Tailscale |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How the pieces fit, data model, job lifecycle, API |
| [docs/OPERATIONS.md](docs/OPERATIONS.md) | Daily use, updates, quotas, troubleshooting, backups |
| [docs/RISKS.md](docs/RISKS.md) | YouTube/copyright/API risks and how this project limits them |

## Quick start
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh                      # http://127.0.0.1:8787
```
Then follow [docs/SETUP.md](docs/SETUP.md) to connect YouTube.

## Tests
```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```
81 tests cover the dashboard API, clip state rules, upload guardrails, the MCP server, the Claude bridge,
the dispatcher and the built-in pipeline. They use a throwaway database and fake `claude`/YouTube calls.

## Status
Working and tested: add source, download, captions, Claude clip selection, ffmpeg cut (1080x1920), dashboard,
approvals, Claude Code session driving the clipper MCP tools, the Claude bridge.
Not yet tested: a real YouTube upload (needs your OAuth credentials), the launchd service, openshorts on macOS.
Not built: clipping while a stream is live, dashboard login.
