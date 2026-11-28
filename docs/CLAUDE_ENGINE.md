# Claude Code engine

With **Settings, Who runs each job = Claude Code session with openshorts**, every job is run by a headless
Claude Code session on your Claude subscription. Claude drives the clipping engine (openshorts) and our
dashboard tools, decides what to keep, trims, writes titles, and later uploads what you approved.

```
Dashboard ──queue──▶ dispatcher (inside the always-on server)
                       │ one fresh session per job:  claude -p <clip-job skill> "Job id: N"
                       ▼
        Claude Code session, allowed tools only:
        ├─ mcp__openshorts : process_video, get_job_status, list_clips, recut_clip, add_subtitles
        │     openshorts' moment picker ──▶ /llm/v1 bridge ──▶ claude -p   (no Gemini key)
        └─ mcp__clipper    : get_job, report_progress, register_clip, finish_job, list_clips, youtube_upload
```
When approved clips exist (and YouTube is connected and under the daily limit), the dispatcher starts a
second, smaller session with the **upload-clips** skill and only the `clipper` tools.

## Subscription, not API key
- `app/claude_cli.py` removes `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` and the Bedrock/Vertex switches
  before every `claude` call, so Claude Code uses the logged-in claude.ai account.
- Check which account that is: `env -u ANTHROPIC_API_KEY claude auth status`.
  If it shows a **Team or Enterprise** plan, that is your organisation's subscription: check that your
  organisation allows this use before running it unattended.
- Every job uses plan usage. Lower **Up to N clips**, or set a smaller **Claude model** in Settings.

## Guardrails (enforced in code, not prompts)
| Rule | Where |
|---|---|
| Uploads only for clips you approved; title/description/privacy come from the dashboard | `clipper_tools.youtube_upload` |
| Daily upload limit and YouTube connection checked before every upload | `clipper_tools.youtube_upload` |
| A published clip can never be approved/re-uploaded again | `main.clip_action` |
| Jobs need your "I have rights" tick; Claude cannot set it | `dispatcher.run_job`, `clipper_tools.register_clip` |
| Clip files only from the openshorts/data folders or localhost URLs, must be a real video | `clipper_tools.register_clip` |
| Sessions get only the `clipper` and `openshorts` MCP tools (no shell, no file edits) | `dispatcher` (`--allowedTools`, `--strict-mcp-config`) |
| A session that ends without calling `finish_job` marks the job failed | `dispatcher.run_job` |

## Install openshorts (needed for this engine)
openshorts ([mutonby/openshorts](https://github.com/mutonby/openshorts), MIT core; its `cloud/` folder is under a
separate commercial license and is not used) runs natively, because Docker on a Mac cannot use the Apple GPU.
Reviewed commit: `cc07e6d`.
```bash
git clone https://github.com/mutonby/openshorts.git vendor/openshorts
cd vendor/openshorts && git checkout cc07e6d
/opt/homebrew/bin/python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt     # large: PyTorch, YOLO, MediaPipe, faster-whisper
cd ../..
```
Then restart the server; the dashboard header stops warning that openshorts is missing.
Not yet verified on macOS: whether every pinned dependency installs on Apple silicon with Python 3.12,
and how long a job takes on CPU. openshorts' own figure is 5-8 minutes per 8-minute video on CPU.
Use `OPENSHORTS_DIR` / `OPENSHORTS_PYTHON` to point at another install.

Without a Gemini key three frame-based openshorts steps fall back (layout picker, screen detector, hook
grounding): you get the default layout and transcript-based hooks.

## Run a job by hand
In a normal Claude Code session in this folder you can use the same skills:
`/clip-job 12` or `/upload-clips` (add the servers from `data/mcp.json` with `claude mcp add` first).

## Verified so far
- A real headless Claude Code session used the `clipper` MCP server end to end: read a job, registered a clip
  (copied and probed with ffprobe), was refused when uploading an unapproved clip, finished the job.
- The `/llm/v1` bridge returned valid OpenAI-format JSON from `claude -p`.
- Not yet run: a full job with openshorts installed, and a real YouTube upload.
