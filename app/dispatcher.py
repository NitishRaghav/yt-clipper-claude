"""Starts one headless Claude Code session (subscription) per job, and one per upload batch."""
import json, os, sys, time
from pathlib import Path
from . import db, claude_cli, clipper_tools, youtube

SKILLS = db.ROOT / ".claude" / "skills"
MCP_CONFIG = db.DATA / "mcp.json"
BRIDGE_URL = os.environ.get("CLIPPER_BRIDGE_URL", "http://127.0.0.1:8787/llm/v1")
JOB_TIMEOUT = int(os.environ.get("CLIPPER_JOB_TIMEOUT", str(3 * 3600)))
UPLOAD_RETRY_SECONDS = 300
_last_upload_try = {"t": 0.0}


def openshorts_dir():
    return clipper_tools.OPENSHORTS_DIR


def openshorts_python():
    return os.environ.get("OPENSHORTS_PYTHON") or str(openshorts_dir() / ".venv" / "bin" / "python")


def openshorts_available():
    return (openshorts_dir() / "mcp_stdio.py").is_file() and Path(openshorts_python()).is_file()


def write_mcp_config():
    servers = {"clipper": {"command": sys.executable, "args": ["-m", "app.clipper_mcp"],
                           "env": {"PYTHONPATH": str(db.ROOT), "CLIPPER_DATA": str(db.DATA),
                                   "OPENSHORTS_DIR": str(openshorts_dir())}}}
    if openshorts_available():
        # sh -c so the server starts inside its own folder (it writes ./output)
        servers["openshorts"] = {
            "command": "/bin/sh",
            "args": ["-c", f'cd "{openshorts_dir()}" && exec "{openshorts_python()}" mcp_stdio.py'],
            "env": {"LLM_BASE_URL": BRIDGE_URL, "LLM_MODEL": "claude-code", "LLM_API_KEY": "unused"}}
    MCP_CONFIG.write_text(json.dumps({"mcpServers": servers}, indent=2))
    return MCP_CONFIG


def skill_text(name):
    text = (SKILLS / name / "SKILL.md").read_text()
    if text.startswith("---"):
        text = text.split("---", 2)[2]
    return text.strip()


def run_job(src):
    sid = src["id"]
    if not openshorts_available():
        db.update("sources", sid, stage="failed",
                  error=f"openshorts not installed at {openshorts_dir()} (see docs/SETUP.md)")
        return
    if not src.get("rights_confirmed"):
        db.update("sources", sid, stage="failed", error="Rights not confirmed: tick 'I have rights' and retry")
        return
    db.update("sources", sid, stage="claude_running", progress=0.01, error=None)
    db.log(sid, "starting Claude Code session (clip-job)")
    prompt = skill_text("clip-job") + f"\n\nJob id: {sid}"
    try:
        text, _ = claude_cli.run(prompt, model=db.setting("claude_model"),
                                 allowed_tools=["mcp__clipper", "mcp__openshorts"],
                                 mcp_config=write_mcp_config(), cwd=str(db.ROOT), timeout=JOB_TIMEOUT)
        db.update("sources", sid, session_log=text[-4000:])
    except Exception as e:
        db.update("sources", sid, session_log=str(e)[-4000:])
        text = str(e)
    s = db.one("SELECT stage FROM sources WHERE id=?", (sid,))
    if s and s["stage"] not in ("done", "failed"):
        db.update("sources", sid, stage="failed", error=("Claude session ended without finishing: " + text)[-1000:])


def uploads_pending():
    if not db.one("SELECT id FROM clips WHERE status='approved' LIMIT 1"):
        return False
    if not youtube.authorized():
        return False
    if clipper_tools.uploads_today() >= int(db.setting("daily_upload_limit")):
        return False
    return time.time() - _last_upload_try["t"] >= UPLOAD_RETRY_SECONDS


def run_uploads():
    _last_upload_try["t"] = time.time()
    db.log(None, "starting Claude Code session (upload-clips)")
    try:
        text, _ = claude_cli.run(skill_text("upload-clips"), model=db.setting("claude_model"),
                                 allowed_tools=["mcp__clipper"], mcp_config=write_mcp_config(),
                                 cwd=str(db.ROOT), timeout=3600)
        db.log(None, "[claude] " + text.strip()[-400:])
    except Exception as e:
        db.log(None, f"upload session failed: {e}"[:500])
