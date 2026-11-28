import json
import pytest
from app import db, pipeline, youtube


def test_parse_clip_json_tolerates_prose_and_fences():
    out = pipeline.parse_clip_json('Sure!\n```json\n[{"start": 1, "end": 30}]\n```')
    assert out == [{"start": 1, "end": 30}]
    with pytest.raises(RuntimeError, match="no JSON"):
        pipeline.parse_clip_json("I cannot help")


def test_transcript_merges_into_8s_lines(tmp_path):
    events = [{"tStartMs": t * 1000, "segs": [{"utf8": f"w{t}"}]} for t in range(0, 20, 2)]
    events.insert(1, {"tStartMs": 500, "segs": [{"utf8": "\n"}]})  # blank segment is skipped
    (tmp_path / "source.en.json3").write_text(json.dumps({"events": events}))
    lines = pipeline.transcript(tmp_path)
    assert lines[0][0] == 0 and lines[0][1].startswith("w0 w2")
    assert all(isinstance(t, (int, float)) for t, _ in lines)
    assert " ".join(x for _, x in lines).split() == [f"w{t}" for t in range(0, 20, 2)]


def test_transcript_prefers_original_language_track(tmp_path):
    (tmp_path / "source.en.json3").write_text(json.dumps({"events": [{"tStartMs": 0, "segs": [{"utf8": "auto"}]}]}))
    (tmp_path / "source.en-orig.json3").write_text(json.dumps({"events": [{"tStartMs": 0, "segs": [{"utf8": "orig"}]}]}))
    assert pipeline.transcript(tmp_path)[0][1] == "orig"


def test_transcript_without_captions_fails(tmp_path):
    with pytest.raises(RuntimeError, match="No captions"):
        pipeline.transcript(tmp_path)


def test_cut_vertical_and_horizontal(monkeypatch, tmp_path):
    cmds = []
    monkeypatch.setattr(pipeline, "sh", lambda cmd, **k: cmds.append(cmd))
    monkeypatch.setattr(pipeline, "MEDIA", tmp_path)
    (tmp_path / "1").mkdir()
    pipeline.cut({"id": 1, "vertical": 1}, 7, "v.mp4", {"start": 5, "end": 25})
    pipeline.cut({"id": 1, "vertical": 0}, 8, "v.mp4", {"start": 5, "end": 25})
    assert "crop=ih*9/16:ih,scale=1080:1920" in cmds[0] and "-vf" not in cmds[1]
    assert cmds[0][cmds[0].index("-ss") + 1] == "5" and cmds[0][-1].endswith("clip_7.mp4")


def test_process_end_to_end_with_fakes(source, monkeypatch, tmp_path):
    sid = source(max_clips=2)
    monkeypatch.setattr(pipeline, "download", lambda s: (tmp_path, tmp_path / "v.mp4"))
    monkeypatch.setattr(pipeline, "transcript", lambda d: [(0, "hello")])
    monkeypatch.setattr(pipeline, "ask_claude", lambda s, l: [
        {"start": 0, "end": 30, "title": "A"},
        {"start": 0, "end": 2, "title": "too short"},          # dropped: < 5s
        {"start": 40, "end": 70, "title": "C"}])              # beyond max_clips=2
    monkeypatch.setattr(pipeline, "cut", lambda s, cid, v, c: tmp_path / f"c{cid}.mp4")
    pipeline.process(db.one("SELECT * FROM sources WHERE id=?", (sid,)))
    clips = db.q("SELECT title, status, description FROM clips")
    assert [c["title"] for c in clips] == ["A"]
    assert clips[0]["status"] == "pending_approval" and "Source:" in clips[0]["description"]
    assert db.one("SELECT stage FROM sources WHERE id=?", (sid,))["stage"] == "done"


def test_process_failure_marks_source_failed(source, monkeypatch):
    sid = source()

    def boom(s):
        raise RuntimeError("HTTP Error 403")
    monkeypatch.setattr(pipeline, "download", boom)
    pipeline.process(db.one("SELECT * FROM sources WHERE id=?", (sid,)))
    s = db.one("SELECT stage, error FROM sources WHERE id=?", (sid,))
    assert s["stage"] == "failed" and "403" in s["error"]


def test_youtube_authorized_reflects_token_file(monkeypatch, tmp_path):
    monkeypatch.setattr(youtube, "TOKEN", tmp_path / "token.json")
    assert youtube.authorized() is False
    (tmp_path / "token.json").write_text("{}")
    assert youtube.authorized() is True


def test_db_migrations_are_idempotent():
    import sqlite3
    for m in db.MIGRATIONS:
        with pytest.raises(sqlite3.OperationalError):
            db._c.execute(m)  # already applied at import
    cols = {r["name"] for r in db.q("PRAGMA table_info(sources)")}
    assert {"rights_confirmed", "notes", "session_log"} <= cols
