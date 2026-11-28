import json
import pytest
from app import db, clipper_tools as T


def test_get_job_returns_fields(source):
    sid = source(notes="funny bits only")
    job = T.get_job(sid)
    assert job["id"] == sid and job["notes"] == "funny bits only" and job["rights_confirmed"] == 1


def test_get_job_missing():
    with pytest.raises(T.ToolError, match="not found"):
        T.get_job(999)


def test_report_progress_updates_and_clamps(source):
    sid = source()
    T.report_progress(sid, "cutting", 5, "hi")
    s = db.one("SELECT stage, progress FROM sources WHERE id=?", (sid,))
    assert s["stage"] == "cutting" and s["progress"] == 1.0
    assert "[claude] cutting: hi" in db.one("SELECT msg FROM logs ORDER BY id DESC LIMIT 1")["msg"]


def test_report_progress_rejects_unknown_stage(source):
    with pytest.raises(T.ToolError, match="stage must be"):
        T.report_progress(source(), "published")


def test_register_clip_requires_rights(source, tiny_mp4):
    with pytest.raises(T.ToolError, match="rights not confirmed"):
        T.register_clip(source(rights_confirmed=0), str(tiny_mp4), "t")


def test_register_clip_requires_mp4(source):
    with pytest.raises(T.ToolError, match=".mp4"):
        T.register_clip(source(), "/etc/passwd", "t")


def test_register_clip_rejects_path_outside_allowed_roots(source, tmp_path):
    f = tmp_path / "x.mp4"
    f.write_bytes(b"0")
    with pytest.raises(T.ToolError, match="must live under"):
        T.register_clip(source(), str(f), "t")
    assert db.one("SELECT status FROM clips")["status"] == "failed"


def test_register_clip_rejects_remote_url(source):
    with pytest.raises(T.ToolError, match="localhost"):
        T.register_clip(source(), "https://evil.example/clip.mp4", "t")


def test_register_clip_rejects_non_video(source):
    bad = db.DATA / "fixtures" / "bad.mp4"
    bad.parent.mkdir(parents=True, exist_ok=True)
    bad.write_text("not a video")
    with pytest.raises(T.ToolError, match="not a readable video"):
        T.register_clip(source(), str(bad), "t")


def test_register_clip_success_copies_and_credits(source, tiny_mp4):
    sid = source()
    out = T.register_clip(sid, str(tiny_mp4), "Great moment", "desc", ["a"], "why", 10, 12)
    c = db.one("SELECT * FROM clips WHERE id=?", (out["clip_id"],))
    assert out["status"] == "pending_approval" and c["status"] == "pending_approval"
    assert c["path"].endswith(f"media/{sid}/clip_{c['id']}.mp4")
    assert "Source: https://www.youtube.com/watch?v=abc" in c["description"]
    assert json.loads(c["tags"]) == ["a"] and c["start"] == 10 and c["end"] == 12
    assert 1.5 < out["seconds"] < 2.5


def test_register_clip_auto_upload_and_duration_fallback(source, tiny_mp4):
    db.run("UPDATE settings SET value='1' WHERE key='auto_upload'")
    db.run("UPDATE settings SET value='0' WHERE key='credit_source'")
    out = T.register_clip(source(), str(tiny_mp4), "t", "d")
    c = db.one("SELECT * FROM clips WHERE id=?", (out["clip_id"],))
    assert c["status"] == "approved" and c["start"] == 0 and c["end"] > 1.5
    assert "Source:" not in c["description"]


def test_register_clip_requires_title(source, tiny_mp4):
    with pytest.raises(T.ToolError, match="title"):
        T.register_clip(source(), str(tiny_mp4), "  ")


def test_finish_job(source):
    sid = source()
    T.finish_job(sid, "failed", "boom")
    s = db.one("SELECT stage, error FROM sources WHERE id=?", (sid,))
    assert s == {"stage": "failed", "error": "boom"}
    with pytest.raises(T.ToolError):
        T.finish_job(sid, "maybe")


def _clip(sid, status, path="x"):
    return db.run("INSERT INTO clips(source_id,title,description,tags,status,path,created,updated)"
                  " VALUES(?,?,?,?,?,?,0,0)", (sid, "T", "D", '["t"]', status, path))


def test_list_clips_filters(source):
    sid = source()
    _clip(sid, "approved"); _clip(sid, "published")
    assert [c["status"] for c in T.list_clips(status="approved")] == ["approved"]
    assert len(T.list_clips(job_id=sid)) == 2


def test_youtube_upload_refuses_unapproved(source, yt_connected):
    cid = _clip(source(), "pending_approval")
    with pytest.raises(T.ToolError, match="only clips the user approved"):
        T.youtube_upload(cid, uploader=lambda *a: "never")


def test_youtube_upload_refuses_when_not_connected(source, monkeypatch):
    from app import youtube
    monkeypatch.setattr(youtube, "authorized", lambda: False)
    cid = _clip(source(), "approved")
    with pytest.raises(T.ToolError, match="not connected"):
        T.youtube_upload(cid)


def test_youtube_upload_respects_daily_limit(source, yt_connected, tiny_mp4):
    db.run("UPDATE settings SET value='1' WHERE key='daily_upload_limit'")
    sid = source()
    _clip(sid, "published")
    db.run("UPDATE clips SET updated=strftime('%s','now')")
    cid = _clip(sid, "approved", str(tiny_mp4))
    with pytest.raises(T.ToolError, match="daily upload limit"):
        T.youtube_upload(cid, uploader=lambda *a: "never")


def test_youtube_upload_success_uses_dashboard_metadata(source, yt_connected, tiny_mp4):
    calls = []
    cid = _clip(source(), "approved", str(tiny_mp4))
    out = T.youtube_upload(cid, uploader=lambda *a: calls.append(a) or "VID123")
    assert out["video_id"] == "VID123"
    assert calls[0][1:] == ("T", "D", ["t"], "private")
    c = db.one("SELECT status, video_id FROM clips WHERE id=?", (cid,))
    assert c == {"status": "published", "video_id": "VID123"}


def test_youtube_upload_failure_marks_failed(source, yt_connected, tiny_mp4):
    cid = _clip(source(), "approved", str(tiny_mp4))

    def boom(*a):
        raise RuntimeError("quotaExceeded")
    with pytest.raises(T.ToolError, match="quotaExceeded"):
        T.youtube_upload(cid, uploader=boom)
    assert db.one("SELECT status FROM clips WHERE id=?", (cid,))["status"] == "failed"


def test_youtube_upload_missing_file(source, yt_connected):
    cid = _clip(source(), "approved", "/nope/missing.mp4")
    with pytest.raises(T.ToolError, match="missing"):
        T.youtube_upload(cid)
