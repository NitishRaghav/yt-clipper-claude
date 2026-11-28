"""Source -> download -> transcript -> Claude picks clips -> ffmpeg cuts."""
import json, re, subprocess, shutil, time
from pathlib import Path
from . import db

MEDIA = db.DATA / "media"
MEDIA.mkdir(exist_ok=True)
CLAUDE = shutil.which("claude") or "/opt/homebrew/bin/claude"
YTDLP = shutil.which("yt-dlp") or "/opt/homebrew/bin/yt-dlp"
FFMPEG = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"


def sh(cmd, source_id=None, timeout=None, on_line=None):
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    out = []
    for line in p.stdout:
        out.append(line)
        if on_line:
            on_line(line)
    p.wait(timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError("".join(out[-15:]).strip() or f"exit {p.returncode}")
    return "".join(out)


def set_stage(sid, stage, progress=0.0, **kw):
    db.update("sources", sid, stage=stage, progress=progress, **kw)
    db.log(sid, f"stage -> {stage}")


def download(src):
    sid = src["id"]
    d = MEDIA / str(sid)
    d.mkdir(exist_ok=True)
    set_stage(sid, "downloading", 0)
    r = subprocess.run([YTDLP, "--dump-single-json", "--no-playlist", src["url"]],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-800:])
    meta = json.loads(r.stdout)
    live = meta.get("is_live") or meta.get("live_status") == "is_live"
    db.update("sources", sid, title=meta.get("title"), kind="live" if live else "vod")

    def prog(line):
        m = re.search(r"\[download\]\s+([\d.]+)%", line)
        if m:
            db.update("sources", sid, progress=float(m.group(1)) / 100)

    cmd = [YTDLP, "--no-playlist", "--no-update", "-f", "bv*[height<=1080]+ba/b[height<=1080]/b",
           "--merge-output-format", "mp4", "--newline", "-o", str(d / "source.%(ext)s")]
    if live:
        cmd.append("--live-from-start")  # records until the stream ends
    sh(cmd + [src["url"]], on_line=prog)
    # captions in a separate call so a subtitle rate-limit can never break the video
    try:
        sh([YTDLP, "--no-playlist", "--no-update", "--skip-download", "--write-auto-subs", "--write-subs",
            "--sub-langs", "en,en-orig", "--sub-format", "json3", "-o", str(d / "source.%(ext)s"), src["url"]])
    except RuntimeError as e:
        db.log(sid, f"caption download warning: {str(e)[-200:]}")
    video = next(d.glob("source.mp4"), None) or next(d.glob("source.*.mp4"), None)
    if not video:
        raise RuntimeError("download produced no mp4")
    db.update("sources", sid, video_path=str(video))
    return d, video


def transcript(d):
    """Return list of (start_seconds, text) lines from YouTube json3 captions."""
    f = next(iter(sorted(d.glob("source*.json3"), key=lambda p: ("orig" not in p.name, p.name))), None)
    if not f:
        raise RuntimeError("No captions available for this video (Whisper fallback not enabled yet).")
    events = json.loads(f.read_text()).get("events", [])
    lines, buf, t0 = [], [], None
    for e in events:
        txt = "".join(s.get("utf8", "") for s in e.get("segs", [])).replace("\n", " ").strip()
        if not txt:
            continue
        s = e.get("tStartMs", 0) / 1000
        if t0 is None:
            t0 = s
        buf.append(txt)
        if s - t0 >= 8:
            lines.append((t0, " ".join(buf)))
            buf, t0 = [], None
    if buf:
        lines.append((t0 or 0, " ".join(buf)))
    return lines


def ask_claude(src, lines):
    text = "\n".join(f"[{int(t)}] {x}" for t, x in lines)[:180_000]
    prompt = f"""You are a YouTube Shorts editor. Below is a timestamped transcript ([seconds] text) of the video "{src.get('title')}".
Pick up to {src['max_clips']} self-contained, highly engaging moments (hooks, punchlines, insights, emotional peaks).
Each clip must be 20-60 seconds, start at a natural sentence start and end at a natural stop.
Reply with ONLY a JSON array, no prose, no code fences. Each item:
{{"start": <seconds>, "end": <seconds>, "title": "<catchy, <=90 chars>", "description": "<1-3 sentences>", "tags": ["..."], "reason": "<why this is engaging>"}}

TRANSCRIPT:
{text}"""
    cmd = [CLAUDE, "-p", "--output-format", "json", "--allowedTools", ""]
    model = db.setting("claude_model")
    if model:
        cmd += ["--model", model]
    r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=900)
    if r.returncode != 0:
        raise RuntimeError("claude failed: " + (r.stderr or r.stdout)[-500:])
    result = json.loads(r.stdout).get("result", "")
    m = re.search(r"\[.*\]", result, re.S)
    if not m:
        raise RuntimeError("Claude returned no JSON: " + result[:300])
    return json.loads(m.group(0))


def cut(src, clip_id, video, c):
    out = MEDIA / str(src["id"]) / f"clip_{clip_id}.mp4"
    vf = ["-vf", "crop=ih*9/16:ih,scale=1080:1920"] if src["vertical"] else []
    sh([FFMPEG, "-y", "-ss", str(c["start"]), "-to", str(c["end"]), "-i", str(video), *vf,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "aac", "-b:a", "160k",
        "-movflags", "+faststart", str(out)])
    return out


def process(src):
    sid = src["id"]
    try:
        d, video = download(src)
        set_stage(sid, "transcribing", 0.5)
        lines = transcript(d)
        set_stage(sid, "analyzing", 0.5)
        picks = ask_claude(db.one("SELECT * FROM sources WHERE id=?", (sid,)), lines)
        src = db.one("SELECT * FROM sources WHERE id=?", (sid,))
        set_stage(sid, "cutting", 0)
        n = 0
        for i, c in enumerate(picks[: src["max_clips"]]):
            start, end = float(c["start"]), float(c["end"])
            if not (5 <= end - start <= 180):
                continue
            desc = c.get("description", "")
            if db.setting("credit_source") == "1":
                desc += f"\n\nSource: {src['url']}"
            cid = db.run(
                "INSERT INTO clips(source_id,start,end,title,description,tags,reason,status,created,updated)"
                " VALUES(?,?,?,?,?,?,?,?,?,?)",
                (sid, start, end, c.get("title", "Clip")[:100], desc, json.dumps(c.get("tags", [])),
                 c.get("reason", ""), "cutting", time.time(), time.time()))
            try:
                path = cut(src, cid, video, c)
                nxt = "approved" if db.setting("auto_upload") == "1" else "pending_approval"
                db.update("clips", cid, path=str(path), status=nxt)
                n += 1
            except Exception as e:
                db.update("clips", cid, status="failed", error=str(e)[:500])
            db.update("sources", sid, progress=(i + 1) / max(1, len(picks)))
        set_stage(sid, "done", 1.0)
        db.log(sid, f"{n} clips cut")
    except Exception as e:
        db.update("sources", sid, stage="failed", error=str(e)[:1000])
        db.log(sid, f"FAILED: {e}")
