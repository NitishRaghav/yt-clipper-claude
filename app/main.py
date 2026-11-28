import json, threading, time, datetime
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from . import db, pipeline, youtube

app = FastAPI(title="YouTube Clipper")
STATIC = db.ROOT / "app" / "static"
paused = {"v": False}


def uploads_today():
    start = datetime.datetime.now().replace(hour=0, minute=0, second=0).timestamp()
    return db.one("SELECT COUNT(*) n FROM clips WHERE status='published' AND updated>=?", (start,))["n"]


def worker():
    # recover jobs interrupted by a restart
    db.run("UPDATE sources SET stage='queued' WHERE stage IN ('downloading','transcribing','analyzing','cutting')")
    db.run("UPDATE clips SET status='approved' WHERE status='uploading'")
    while True:
        try:
            if paused["v"]:
                time.sleep(2); continue
            src = db.one("SELECT * FROM sources WHERE stage='queued' ORDER BY id LIMIT 1")
            if src:
                pipeline.process(src); continue
            clip = db.one("SELECT * FROM clips WHERE status='approved' ORDER BY id LIMIT 1")
            if clip and youtube.authorized() and uploads_today() < int(db.setting("daily_upload_limit")):
                db.update("clips", clip["id"], status="uploading")
                try:
                    vid = youtube.upload(clip["path"], clip["title"], clip["description"],
                                         json.loads(clip["tags"] or "[]"), db.setting("privacy"))
                    db.update("clips", clip["id"], status="published", video_id=vid, error=None)
                    db.log(clip["source_id"], f"uploaded clip {clip['id']} -> {vid}")
                except Exception as e:
                    db.update("clips", clip["id"], status="failed", error=str(e)[:500])
                continue
        except Exception as e:
            print("worker error:", e)
        time.sleep(3)


@app.on_event("startup")
def start():
    threading.Thread(target=worker, daemon=True).start()


class NewSource(BaseModel):
    url: str
    vertical: bool = True
    max_clips: int = 5


class ClipEdit(BaseModel):
    title: str | None = None
    description: str | None = None


class Settings(BaseModel):
    auto_upload: bool | None = None
    daily_upload_limit: int | None = None
    privacy: str | None = None
    credit_source: bool | None = None
    claude_model: str | None = None


@app.get("/api/state")
def state():
    return {
        "sources": db.q("SELECT * FROM sources ORDER BY id DESC LIMIT 100"),
        "clips": db.q("SELECT * FROM clips ORDER BY id DESC LIMIT 300"),
        "logs": db.q("SELECT * FROM logs ORDER BY id DESC LIMIT 60"),
        "settings": {r["key"]: r["value"] for r in db.q("SELECT * FROM settings")},
        "youtube_authorized": youtube.authorized(),
        "client_secret_present": youtube.SECRETS.exists(),
        "uploads_today": uploads_today(),
        "paused": paused["v"],
    }


@app.post("/api/sources")
def add_source(s: NewSource):
    now = time.time()
    sid = db.run("INSERT INTO sources(url,vertical,max_clips,created,updated) VALUES(?,?,?,?,?)",
                 (s.url.strip(), int(s.vertical), s.max_clips, now, now))
    return {"id": sid}


@app.post("/api/sources/{sid}/retry")
def retry(sid: int):
    db.update("sources", sid, stage="queued", progress=0, error=None)


@app.delete("/api/sources/{sid}")
def del_source(sid: int):
    db.run("DELETE FROM clips WHERE source_id=? AND status!='published'", (sid,))
    db.run("DELETE FROM sources WHERE id=?", (sid,))


@app.post("/api/clips/{cid}/{action}")
def clip_action(cid: int, action: str):
    m = {"approve": "approved", "reject": "rejected", "retry": "approved"}
    if action not in m:
        raise HTTPException(400)
    db.update("clips", cid, status=m[action], error=None)


@app.patch("/api/clips/{cid}")
def edit_clip(cid: int, e: ClipEdit):
    d = {k: v for k, v in e.model_dump().items() if v is not None}
    if d:
        db.update("clips", cid, **d)


@app.post("/api/pause/{on}")
def pause(on: int):
    paused["v"] = bool(on)


@app.post("/api/settings")
def set_settings(s: Settings):
    for k, v in s.model_dump().items():
        if v is not None:
            db.run("INSERT OR REPLACE INTO settings VALUES(?,?)", (k, str(int(v)) if isinstance(v, bool) else str(v)))


@app.get("/media/clip/{cid}")
def media(cid: int):
    c = db.one("SELECT path FROM clips WHERE id=?", (cid,))
    if not c or not c["path"]:
        raise HTTPException(404)
    return FileResponse(c["path"], media_type="video/mp4")


app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
