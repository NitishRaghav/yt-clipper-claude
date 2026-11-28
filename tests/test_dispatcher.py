import json, time
import pytest
from app import db, dispatcher as D, claude_cli, clipper_tools, youtube


@pytest.fixture
def fake_openshorts(tmp_path, monkeypatch):
    d = tmp_path / "openshorts"
    (d / ".venv" / "bin").mkdir(parents=True)
    (d / "mcp_stdio.py").write_text("")
    (d / ".venv" / "bin" / "python").write_text("")
    monkeypatch.setattr(clipper_tools, "OPENSHORTS_DIR", d)
    return d


def test_mcp_config_without_openshorts_has_only_clipper():
    cfg = json.loads(D.write_mcp_config().read_text())["mcpServers"]
    assert set(cfg) == {"clipper"}
    assert cfg["clipper"]["args"] == ["-m", "app.clipper_mcp"]
    assert cfg["clipper"]["env"]["CLIPPER_DATA"] == str(db.DATA)


def test_mcp_config_with_openshorts_points_llm_at_bridge(fake_openshorts):
    cfg = json.loads(D.write_mcp_config().read_text())["mcpServers"]
    o = cfg["openshorts"]
    assert o["env"]["LLM_BASE_URL"].endswith("/llm/v1") and "mcp_stdio.py" in o["args"][1]
    assert "GEMINI_API_KEY" not in o["env"]


def test_skill_text_strips_frontmatter():
    t = D.skill_text("clip-job")
    assert not t.startswith("---") and "clipper.get_job" in t
    assert "Never upload" in t


def test_run_job_fails_without_openshorts(source):
    sid = source()
    D.run_job(db.one("SELECT * FROM sources WHERE id=?", (sid,)))
    s = db.one("SELECT stage, error FROM sources WHERE id=?", (sid,))
    assert s["stage"] == "failed" and "openshorts not installed" in s["error"]


def test_run_job_requires_rights(source, fake_openshorts):
    sid = source(rights_confirmed=0)
    D.run_job(db.one("SELECT * FROM sources WHERE id=?", (sid,)))
    assert "Rights not confirmed" in db.one("SELECT error FROM sources WHERE id=?", (sid,))["error"]


def test_run_job_session_that_finishes(source, fake_openshorts, monkeypatch):
    sid = source()
    seen = {}

    def fake_run(prompt, **kw):
        seen.update(kw, prompt=prompt)
        db.update("sources", sid, stage="done")  # what finish_job would do
        return "2 clips registered", {}
    monkeypatch.setattr(claude_cli, "run", fake_run)
    D.run_job(db.one("SELECT * FROM sources WHERE id=?", (sid,)))
    s = db.one("SELECT stage, session_log FROM sources WHERE id=?", (sid,))
    assert s == {"stage": "done", "session_log": "2 clips registered"}
    assert seen["allowed_tools"] == ["mcp__clipper", "mcp__openshorts"]
    assert seen["prompt"].endswith(f"Job id: {sid}")


def test_run_job_session_that_stops_early_is_failed(source, fake_openshorts, monkeypatch):
    sid = source()
    monkeypatch.setattr(claude_cli, "run", lambda p, **k: ("I got distracted", {}))
    D.run_job(db.one("SELECT * FROM sources WHERE id=?", (sid,)))
    s = db.one("SELECT stage, error FROM sources WHERE id=?", (sid,))
    assert s["stage"] == "failed" and "ended without finishing" in s["error"]


def test_run_job_session_crash_is_failed(source, fake_openshorts, monkeypatch):
    sid = source()

    def boom(p, **k):
        raise RuntimeError("usage limit reached")
    monkeypatch.setattr(claude_cli, "run", boom)
    D.run_job(db.one("SELECT * FROM sources WHERE id=?", (sid,)))
    assert "usage limit" in db.one("SELECT error FROM sources WHERE id=?", (sid,))["error"]


def test_uploads_pending_conditions(source, monkeypatch):
    D._last_upload_try["t"] = 0
    assert D.uploads_pending() is False                     # nothing approved
    db.run("INSERT INTO clips(source_id,title,status,created,updated) VALUES(?,?,?,0,0)", (source(), "t", "approved"))
    monkeypatch.setattr(youtube, "authorized", lambda: False)
    assert D.uploads_pending() is False                     # not connected
    monkeypatch.setattr(youtube, "authorized", lambda: True)
    assert D.uploads_pending() is True
    D._last_upload_try["t"] = time.time()
    assert D.uploads_pending() is False                     # backoff after a recent session


def test_run_uploads_only_allows_clipper_tools(monkeypatch):
    seen = {}
    monkeypatch.setattr(claude_cli, "run", lambda p, **k: seen.update(k, p=p) or ("1 uploaded", {}))
    D.run_uploads()
    assert seen["allowed_tools"] == ["mcp__clipper"] and "youtube_upload" in seen["p"]
