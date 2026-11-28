# Architecture

One Python process (FastAPI + uvicorn) on the Mac mini. It serves the dashboard and runs a background worker thread.
State lives in SQLite (`data/clipper.db`); media lives in `data/media/<source_id>/`.

```
Browser ──HTTP──▶ FastAPI (app/main.py) ──▶ SQLite (app/db.py)
                       │                        ▲
                       └── worker thread ───────┘
                            ├─ pipeline.py : yt-dlp → captions → claude -p → ffmpeg
                            └─ youtube.py  : YouTube Data API v3 upload
```

## Files
| File | Role |
|---|---|
| `app/main.py` | API routes, static dashboard, worker loop (one job at a time) |
| `app/pipeline.py` | download, caption parsing, Claude call, ffmpeg cutting |
| `app/youtube.py` | OAuth token handling and resumable upload; `python -m app.youtube auth` |
| `app/db.py` | SQLite schema, helpers, settings defaults |
| `app/static/index.html` | the whole dashboard (vanilla JS, polls `/api/state` every 3 s) |
| `app/claude_cli.py` | runs `claude -p` with API-key variables removed (subscription only) |
| `app/bridge.py` | OpenAI-compatible `/llm/v1/chat/completions` backed by `claude -p` |
| `app/clipper_tools.py`, `app/clipper_mcp.py` | job/clip/upload tools with guardrails, served over stdio MCP |
| `app/dispatcher.py` | starts one Claude Code session per job and per upload batch |
| `.claude/skills/clip-job`, `.claude/skills/upload-clips` | instructions those sessions follow |

The Claude Code engine is described in [CLAUDE_ENGINE.md](CLAUDE_ENGINE.md).
| `run.sh`, `com.clipper.dashboard.plist` | start script and launchd service |

## Job lifecycle
Source `stage`: `queued → downloading → transcribing → analyzing → cutting → done` (or `failed`).
Clip `status`: `cutting → pending_approval → approved → uploading → published` (or `rejected` / `failed`).

1. Dashboard `POST /api/sources` creates a source with stage `queued`.
2. The worker picks the oldest queued source and runs `pipeline.process`:
   - yt-dlp downloads video (max 1080p) to mp4. Livestreams use `--live-from-start` and are recorded until they end.
   - A second yt-dlp call fetches English captions (`json3`). It is separate so a caption rate-limit cannot break the video.
   - Captions are merged into ~8 s lines: `[seconds] text`.
   - `claude -p --output-format json` receives the transcript and returns a JSON array of
     `{start, end, title, description, tags, reason}`. Clips outside 5-180 s are dropped.
   - ffmpeg cuts each clip (H.264/AAC, optional `crop=ih*9/16:ih,scale=1080:1920`).
   - Clips become `pending_approval`, or `approved` when auto-upload is on.
3. When no source is queued, the worker uploads the oldest `approved` clip if YouTube is authorized and today's
   uploads are below the daily limit.
4. On startup, interrupted jobs are reset (`downloading`... → `queued`, `uploading` → `approved`).

## Tables
- `sources(id, url, title, kind, vertical, max_clips, stage, progress, error, video_path, created, updated)`
- `clips(id, source_id, start, end, title, description, tags, reason, status, path, video_id, error, created, updated)`
- `settings(key, value)`: `auto_upload`, `daily_upload_limit`, `privacy`, `credit_source`, `claude_model`
- `logs(id, ts, source_id, msg)`

## HTTP API
| Method | Path | Purpose |
|---|---|---|
| GET | `/api/state` | sources, clips, logs, settings, YouTube status, uploads today, paused |
| POST | `/api/sources` | `{url, vertical, max_clips}` |
| POST | `/api/sources/{id}/retry` | re-queue a failed source |
| DELETE | `/api/sources/{id}` | remove source and unpublished clips |
| POST | `/api/clips/{id}/approve` `/reject` `/retry` | approval actions |
| PATCH | `/api/clips/{id}` | edit title/description |
| POST | `/api/pause/{0\|1}` | pause/resume the worker |
| POST | `/api/settings` | change settings |
| GET | `/media/clip/{id}` | stream a clip mp4 |

## Design decisions
- **Claude only for judgment**: picking moments and writing titles. Download, cutting and upload are plain code, so retries are free and deterministic.
- **Upload is not done by Claude**: it calls the YouTube API directly with your OAuth token.
- **One worker, one job at a time**: simple, and fine for a single Mac mini.
- **Secrets stay local**: `data/client_secret.json` and `data/token.json` are git-ignored.
- **No inbound exposure**: the app binds to 127.0.0.1; remote access goes through Tailscale.

## Known gaps
- Live streams are clipped only after they end. Clip-while-live needs chunked recording and incremental analysis.
- No Whisper fallback when a video has no captions (the job fails with a clear message).
- No dashboard login (rely on Tailscale Serve).
- The 9:16 conversion is a center crop, not face/subject tracking.
