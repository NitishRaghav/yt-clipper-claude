import pytest
from fastapi.testclient import TestClient
from app import db, main, pipeline, dispatcher
from app.main import app

client = TestClient(app)


def test_state_shape():
    s = client.get("/api/state").json()
    assert {"sources", "clips", "logs", "settings", "youtube_authorized", "uploads_today",
            "paused", "openshorts_available"} <= s.keys()
    assert s["settings"]["engine"] == "builtin"


def test_add_source_stores_rights_and_notes():
    r = client.post("/api/sources", json={"url": " https://youtu.be/x ", "max_clips": 4,
                                          "rights_confirmed": True, "notes": "funny"})
    s = db.one("SELECT * FROM sources WHERE id=?", (r.json()["id"],))
    assert s["url"] == "https://youtu.be/x" and s["rights_confirmed"] == 1 and s["notes"] == "funny"


@pytest.mark.parametrize("body", [{"url": "file:///etc/passwd"}, {"url": "https://youtu.be/x", "max_clips": 99}])
def test_add_source_validation(body):
    assert client.post("/api/sources", json=body).status_code == 400


def test_rights_toggle_and_retry(source):
    sid = source(rights_confirmed=0, stage="failed")
    client.post(f"/api/sources/{sid}/rights/1")
    client.post(f"/api/sources/{sid}/retry")
    s = db.one("SELECT rights_confirmed, stage FROM sources WHERE id=?", (sid,))
    assert s == {"rights_confirmed": 1, "stage": "queued"}


def _clip(sid, status, path="p.mp4"):
    return db.run("INSERT INTO clips(source_id,title,status,path,created,updated) VALUES(?,?,?,?,0,0)",
                  (sid, "t", status, path))


@pytest.mark.parametrize("status,action,code,new", [
    ("pending_approval", "approve", 200, "approved"),
    ("pending_approval", "reject", 200, "rejected"),
    ("failed", "retry", 200, "approved"),
    ("published", "approve", 409, "published"),   # never re-upload a published clip
    ("published", "retry", 409, "published"),
    ("uploading", "reject", 409, "uploading"),
])
def test_clip_transitions(source, status, action, code, new):
    cid = _clip(source(), status)
    assert client.post(f"/api/clips/{cid}/{action}").status_code == code
    assert db.one("SELECT status FROM clips WHERE id=?", (cid,))["status"] == new


def test_clip_approve_without_file_is_rejected(source):
    cid = _clip(source(), "pending_approval", None)
    assert client.post(f"/api/clips/{cid}/approve").status_code == 409


def test_clip_unknown_action_and_missing(source):
    assert client.post(f"/api/clips/{_clip(source(), 'failed')}/delete").status_code == 400
    assert client.post("/api/clips/999/approve").status_code == 404


def test_edit_clip(source):
    cid = _clip(source(), "pending_approval")
    client.patch(f"/api/clips/{cid}", json={"title": "New"})
    assert db.one("SELECT title FROM clips WHERE id=?", (cid,))["title"] == "New"


@pytest.mark.parametrize("body", [{"engine": "gpt"}, {"privacy": "secret"}, {"daily_upload_limit": 1000}])
def test_settings_validation(body):
    assert client.post("/api/settings", json=body).status_code == 400


def test_settings_save():
    client.post("/api/settings", json={"engine": "claude", "auto_upload": True})
    assert db.setting("engine") == "claude" and db.setting("auto_upload") == "1"


def test_delete_source_keeps_published(source):
    sid = source()
    _clip(sid, "published"); _clip(sid, "pending_approval")
    client.delete(f"/api/sources/{sid}")
    assert [c["status"] for c in db.q("SELECT status FROM clips")] == ["published"]


def test_media_404(source):
    assert client.get("/media/clip/999").status_code == 404


def test_recover_requeues_interrupted_work(source):
    sid = source(stage="claude_running")
    cid = _clip(sid, "uploading")
    main.recover()
    assert db.one("SELECT stage FROM sources WHERE id=?", (sid,))["stage"] == "queued"
    assert db.one("SELECT status FROM clips WHERE id=?", (cid,))["status"] == "approved"


def test_tick_builtin_engine_uses_pipeline(source, monkeypatch):
    ran = []
    monkeypatch.setattr(pipeline, "process", lambda s: ran.append(("pipeline", s["id"])))
    monkeypatch.setattr(dispatcher, "run_job", lambda s: ran.append(("claude", s["id"])))
    sid = source()
    assert main.tick() and ran == [("pipeline", sid)]


def test_tick_claude_engine_uses_dispatcher(source, monkeypatch):
    db.run("UPDATE settings SET value='claude' WHERE key='engine'")
    ran = []
    monkeypatch.setattr(pipeline, "process", lambda s: ran.append("pipeline"))
    monkeypatch.setattr(dispatcher, "run_job", lambda s: ran.append("claude"))
    source()
    assert main.tick() and ran == ["claude"]


def test_tick_claude_engine_starts_upload_session(monkeypatch):
    db.run("UPDATE settings SET value='claude' WHERE key='engine'")
    monkeypatch.setattr(dispatcher, "uploads_pending", lambda: True)
    ran = []
    monkeypatch.setattr(dispatcher, "run_uploads", lambda: ran.append(1))
    assert main.tick() and ran == [1]


def test_tick_idle_returns_false():
    assert main.tick() is False
