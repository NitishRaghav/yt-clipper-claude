import threading, time
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from . import db, pipeline, youtube, bridge, dispatcher, clipper_tools

app = FastAPI(title="YouTube Clipper")
app.include_router(bridge.router)
STATIC = db.ROOT / "app" / "static"
paused = {"v": False}
RUNNING_STAGES = ("downloading", "transcribing", "analyzing", "cutting", "editing", "reviewing", "claude_running")
uploads_today = clipper_tools.uploads_today


def recover():
    """Re-queue work a restart interrupted."""
    marks = ",".join("?" * len(RUNNING_STAGES))
    db.run(f"UPDATE sources SET stage='queued' WHERE stage IN ({marks})", RUNNING_STAGES)
    db.run("UPDATE clips SET status='approved' WHERE status='uploading'")


def tick():
    """One unit of work. Returns True if something ran."""
    claude = db.setting("engine") == "claude"
    src = db.one("SELECT * FROM sources WHERE stage='queued' ORDER BY id LIMIT 1")
    if src:
        (dispatcher.run_job if claude else pipeline.process)(src)
        return True
    if claude:
        if dispatcher.uploads_pending():
            dispatcher.run_uploads()
            return True
        return False
    clip = db.one("SELECT id FROM clips WHERE status='approved' ORDER BY id LIMIT 1")
    if clip and youtube.authorized() and uploads_today() < int(db.setting("daily_upload_limit")):
        try:
            clipper_tools.youtube_upload(clip["id"])
        except clipper_tools.ToolError as e:
            db.log(None, f"upload: {e}")
        return True
    return False


def worker():
    recover()
    while True:
        try:
            if not paused["v"] and tick():
                continue
        except Exception as e:
            print("worker error:", e)
        time.sleep(3)


@asynccontextmanager
async def lifespan(_app):
    threading.Thread(target=worker, daemon=True).start()
    yield


app.router.lifespan_context = lifespan


class NewSource(BaseModel):
    url: str
    vertical: bool = True
    max_clips: int = 5
    rights_confirmed: bool = False
    notes: str = ""


class ClipEdit(BaseModel):
    title: str | None = None
    description: str | None = None


class Settings(BaseModel):
    auto_upload: bool | None = None
    daily_upload_limit: int | None = None
    privacy: str | None = None
    credit_source: bool | None = None
    claude_model: str | None = None
    engine: str | None = None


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
        "openshorts_available": dispatcher.openshorts_available(),
    }


@app.post("/api/sources")
def add_source(s: NewSource):
    url = s.url.strip()
    if not url.startswith(("https://", "http://")):
        raise HTTPException(400, "URL must start with https://")
    if not 1 <= s.max_clips <= 15:
        raise HTTPException(400, "max_clips must be 1-15")
    now = time.time()
    sid = db.run("INSERT INTO sources(url,vertical,max_clips,rights_confirmed,notes,created,updated)"
                 " VALUES(?,?,?,?,?,?,?)",
                 (url, int(s.vertical), s.max_clips, int(s.rights_confirmed), s.notes.strip()[:1000], now, now))
    return {"id": sid}


@app.post("/api/sources/{sid}/rights/{on}")
def set_rights(sid: int, on: int):
    db.update("sources", sid, rights_confirmed=int(bool(on)))


@app.post("/api/sources/{sid}/retry")
def retry(sid: int):
    db.update("sources", sid, stage="queued", progress=0, error=None)


@app.delete("/api/sources/{sid}")
def del_source(sid: int):
    db.run("DELETE FROM clips WHERE source_id=? AND status!='published'", (sid,))
    db.run("DELETE FROM sources WHERE id=?", (sid,))


@app.post("/api/clips/{cid}/{action}")
def clip_action(cid: int, action: str):
    # action -> (allowed current statuses, new status). Published clips can never be re-queued.
    m = {"approve": (("pending_approval", "rejected"), "approved"),
         "reject": (("pending_approval", "approved", "failed"), "rejected"),
         "retry": (("failed",), "approved")}
    if action not in m:
        raise HTTPException(400, "unknown action")
    c = db.one("SELECT status, path FROM clips WHERE id=?", (cid,))
    if not c:
        raise HTTPException(404)
    allowed, new = m[action]
    if c["status"] not in allowed:
        raise HTTPException(409, f"cannot {action} a clip that is {c['status']}")
    if new == "approved" and not c["path"]:
        raise HTTPException(409, "clip has no video file")
    db.update("clips", cid, status=new, error=None)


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
    if s.engine is not None and s.engine not in ("builtin", "claude"):
        raise HTTPException(400, "engine must be builtin or claude")
    if s.privacy is not None and s.privacy not in ("private", "unlisted", "public"):
        raise HTTPException(400, "privacy must be private, unlisted or public")
    if s.daily_upload_limit is not None and not 0 <= s.daily_upload_limit <= 100:
        raise HTTPException(400, "daily_upload_limit must be 0-100")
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
