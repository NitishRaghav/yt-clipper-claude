"""Tools a Claude Code session uses to run a clip job. Guardrails live here, not in prompts."""
import datetime, json, os, shutil, subprocess, time, urllib.parse, urllib.request
from pathlib import Path
from . import db

MEDIA = db.DATA / "media"
OPENSHORTS_DIR = Path(os.environ.get("OPENSHORTS_DIR") or db.ROOT / "vendor" / "openshorts").resolve()
FFPROBE = shutil.which("ffprobe") or "/opt/homebrew/bin/ffprobe"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
STAGES = {"downloading", "transcribing", "analyzing", "cutting", "editing", "reviewing"}


class ToolError(Exception):
    """Shown to Claude as a tool error; the message says how to fix it."""


def _source(job_id):
    s = db.one("SELECT * FROM sources WHERE id=?", (int(job_id),))
    if not s:
        raise ToolError(f"job {job_id} not found")
    return s


def uploads_today():
    start = datetime.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    return db.one("SELECT COUNT(*) n FROM clips WHERE status='published' AND updated>=?", (start,))["n"]


def get_job(job_id):
    s = _source(job_id)
    return {k: s[k] for k in ("id", "url", "title", "max_clips", "vertical", "rights_confirmed", "notes", "stage")}


def report_progress(job_id, stage, progress=0.0, message=""):
    _source(job_id)
    if stage not in STAGES:
        raise ToolError(f"stage must be one of {sorted(STAGES)}")
    db.update("sources", int(job_id), stage=stage, progress=max(0.0, min(1.0, float(progress))))
    db.log(int(job_id), f"[claude] {stage}: {message}"[:500])
    return {"ok": True}


def _allowed_path(p: Path):
    p = p.resolve()
    for root in (OPENSHORTS_DIR, db.DATA.resolve()):
        if p == root or root in p.parents:
            return p
    raise ToolError(f"clip files must live under {OPENSHORTS_DIR} or {db.DATA}")


def _fetch(source, dest: Path):
    """Copy a clip from a local path or a localhost URL into our media folder."""
    u = urllib.parse.urlparse(source)
    if u.scheme in ("http", "https"):
        if u.hostname not in LOCAL_HOSTS:
            raise ToolError("only localhost URLs are accepted (download clips from the local openshorts server)")
        with urllib.request.urlopen(source, timeout=120) as r, open(dest, "wb") as f:
            shutil.copyfileobj(r, f)
    else:
        src = _allowed_path(Path(source))
        if not src.is_file():
            raise ToolError(f"file not found: {src}")
        shutil.copyfile(src, dest)


def _probe_seconds(path: Path):
    r = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        raise ToolError("file is not a readable video")


def register_clip(job_id, source, title, description="", tags=None, reason="", start=None, end=None):
    s = _source(job_id)
    if not s["rights_confirmed"]:
        raise ToolError("rights not confirmed for this job; the user must tick 'I have rights' on the dashboard")
    if not str(source).lower().split("?")[0].endswith(".mp4"):
        raise ToolError("source must be an .mp4 file or URL")
    title = (title or "").strip()
    if not title:
        raise ToolError("title is required")
    now = time.time()
    cid = db.run("INSERT INTO clips(source_id,start,end,title,description,tags,reason,status,origin,created,updated)"
                 " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                 (int(job_id), start, end, title[:100], description[:4900], json.dumps(tags or []),
                  reason[:1000], "cutting", str(source)[:500], now, now))
    dest_dir = MEDIA / str(job_id)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"clip_{cid}.mp4"
    try:
        _fetch(str(source), dest)
        dur = _probe_seconds(dest)
    except Exception as e:
        db.update("clips", cid, status="failed", error=str(e)[:500])
        dest.unlink(missing_ok=True)
        raise ToolError(str(e)) if not isinstance(e, ToolError) else e
    if db.setting("credit_source") == "1" and s["url"] not in description:
        db.update("clips", cid, description=(description + f"\n\nSource: {s['url']}")[:4900])
    if start is None or end is None:
        db.update("clips", cid, start=0, end=dur)
    status = "approved" if db.setting("auto_upload") == "1" else "pending_approval"
    db.update("clips", cid, path=str(dest), status=status)
    db.log(int(job_id), f"[claude] registered clip {cid} ({dur:.0f}s): {title}")
    return {"clip_id": cid, "status": status, "seconds": round(dur, 1)}


def finish_job(job_id, status, message=""):
    _source(job_id)
    if status not in ("done", "failed"):
        raise ToolError("status must be 'done' or 'failed'")
    db.update("sources", int(job_id), stage=status, progress=1.0 if status == "done" else 0,
              error=None if status == "done" else message[:1000])
    db.log(int(job_id), f"[claude] job {status}: {message}"[:500])
    return {"ok": True}


def list_clips(status=None, job_id=None):
    sql, args = "SELECT id,source_id,title,status,start,end,video_id,error FROM clips WHERE 1=1", []
    if status:
        sql += " AND status=?"; args.append(status)
    if job_id is not None:
        sql += " AND source_id=?"; args.append(int(job_id))
    return db.q(sql + " ORDER BY id", args)


def youtube_upload(clip_id, uploader=None):
    """Upload one approved clip. Metadata comes from the dashboard, not from the caller."""
    from . import youtube
    c = db.one("SELECT * FROM clips WHERE id=?", (int(clip_id),))
    if not c:
        raise ToolError(f"clip {clip_id} not found")
    if c["status"] != "approved":
        raise ToolError(f"clip {clip_id} is '{c['status']}'; only clips the user approved can be uploaded")
    if not youtube.authorized():
        raise ToolError("YouTube is not connected; the user must run the auth step in docs/SETUP.md")
    limit = int(db.setting("daily_upload_limit"))
    if uploads_today() >= limit:
        raise ToolError(f"daily upload limit reached ({limit}); try again tomorrow")
    if not c["path"] or not Path(c["path"]).is_file():
        raise ToolError("clip file is missing")
    db.update("clips", c["id"], status="uploading")
    try:
        vid = (uploader or youtube.upload)(c["path"], c["title"], c["description"] or "",
                                           json.loads(c["tags"] or "[]"), db.setting("privacy"))
    except Exception as e:
        db.update("clips", c["id"], status="failed", error=str(e)[:500])
        raise ToolError(f"upload failed: {e}")
    db.update("clips", c["id"], status="published", video_id=vid, error=None)
    db.log(c["source_id"], f"[claude] uploaded clip {c['id']} -> https://youtu.be/{vid}")
    return {"clip_id": c["id"], "video_id": vid, "url": f"https://youtu.be/{vid}"}
