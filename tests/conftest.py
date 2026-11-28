import os, shutil, subprocess, sys, tempfile
from pathlib import Path

# Isolate every test run from the real data/ folder BEFORE the app is imported.
_TMP = Path(tempfile.mkdtemp(prefix="clipper-test-"))
os.environ["CLIPPER_DATA"] = str(_TMP / "data")
os.environ["OPENSHORTS_DIR"] = str(_TMP / "openshorts")
(_TMP / "data").mkdir()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from app import db, clipper_tools, youtube

FFMPEG = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"


@pytest.fixture(autouse=True)
def clean_db():
    for t in ("sources", "clips", "logs", "settings"):
        db.run(f"DELETE FROM {t}")
    for k, v in db.DEFAULTS.items():
        db.run("INSERT INTO settings VALUES(?,?)", (k, v))
    yield


@pytest.fixture
def source():
    def make(**kw):
        row = {"url": "https://www.youtube.com/watch?v=abc", "max_clips": 3, "vertical": 1,
               "rights_confirmed": 1, "stage": "queued", "notes": ""}
        row.update(kw)
        cols = ",".join(row)
        return db.run(f"INSERT INTO sources({cols},created,updated) VALUES({','.join('?' * len(row))},0,0)",
                      tuple(row.values()))
    return make


@pytest.fixture(scope="session")
def tiny_mp4():
    """A real 2-second mp4 inside the allowed data folder."""
    p = db.DATA / "fixtures" / "tiny.mp4"
    p.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=160x284:rate=10",
                    "-f", "lavfi", "-i", "sine=frequency=440", "-t", "2", "-c:v", "libx264",
                    "-c:a", "aac", "-shortest", str(p)], check=True)
    return p


@pytest.fixture
def yt_connected(monkeypatch):
    monkeypatch.setattr(youtube, "authorized", lambda: True)


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_TMP, ignore_errors=True)
