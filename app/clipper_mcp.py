"""Stdio MCP server exposing app.clipper_tools to Claude Code.

Run: python -m app.clipper_mcp   (Claude Code launches it from data/mcp.json)
"""
import json, sys, traceback
from . import clipper_tools as T

JOB = {"type": "integer", "description": "Dashboard job (source) id"}
TOOLS = [
    {"name": "get_job", "description": "Read the job: URL, max clips, 9:16 flag, the user's notes, and whether the user confirmed rights.",
     "inputSchema": {"type": "object", "properties": {"job_id": JOB}, "required": ["job_id"]}, "fn": T.get_job},
    {"name": "report_progress", "description": "Show progress on the dashboard. stage: downloading|transcribing|analyzing|cutting|editing|reviewing; progress 0-1.",
     "inputSchema": {"type": "object", "properties": {"job_id": JOB, "stage": {"type": "string"},
                     "progress": {"type": "number"}, "message": {"type": "string"}},
                     "required": ["job_id", "stage"]}, "fn": T.report_progress},
    {"name": "register_clip", "description": "Hand a finished clip to the dashboard for the user's approval. source: a local .mp4 path under the openshorts or data folder, or a localhost URL to the .mp4.",
     "inputSchema": {"type": "object", "properties": {
         "job_id": JOB, "source": {"type": "string"}, "title": {"type": "string", "description": "<=100 chars"},
         "description": {"type": "string"}, "tags": {"type": "array", "items": {"type": "string"}},
         "reason": {"type": "string", "description": "Why this moment is worth clipping"},
         "start": {"type": "number", "description": "Start second in the source video"},
         "end": {"type": "number", "description": "End second in the source video"}},
         "required": ["job_id", "source", "title"]}, "fn": T.register_clip},
    {"name": "finish_job", "description": "Mark the job done or failed (with a short reason).",
     "inputSchema": {"type": "object", "properties": {"job_id": JOB, "status": {"type": "string", "enum": ["done", "failed"]},
                     "message": {"type": "string"}}, "required": ["job_id", "status"]}, "fn": T.finish_job},
    {"name": "list_clips", "description": "List clips, optionally filtered by status (pending_approval|approved|published|failed|rejected) or job.",
     "inputSchema": {"type": "object", "properties": {"status": {"type": "string"}, "job_id": JOB}}, "fn": T.list_clips},
    {"name": "youtube_upload", "description": "Upload one clip the user approved to YouTube. Title, description and privacy come from the dashboard. Fails for unapproved clips or when the daily limit is reached.",
     "inputSchema": {"type": "object", "properties": {"clip_id": {"type": "integer"}}, "required": ["clip_id"]}, "fn": T.youtube_upload},
]
BY_NAME = {t["name"]: t for t in TOOLS}


def handle(msg):
    """Return the JSON-RPC response for one message, or None for notifications."""
    mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
    if mid is None:
        return None
    if method == "initialize":
        result = {"protocolVersion": params.get("protocolVersion", "2025-06-18"),
                  "capabilities": {"tools": {}},
                  "serverInfo": {"name": "clipper", "version": "1.0.0"}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [{k: v for k, v in t.items() if k != "fn"} for t in TOOLS]}
    elif method == "tools/call":
        tool = BY_NAME.get(params.get("name"))
        if not tool:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": "unknown tool"}}
        try:
            out = tool["fn"](**(params.get("arguments") or {}))
            result = {"content": [{"type": "text", "text": json.dumps(out, default=str)}]}
        except T.ToolError as e:
            result = {"content": [{"type": "text", "text": str(e)}], "isError": True}
        except TypeError as e:
            result = {"content": [{"type": "text", "text": f"bad arguments: {e}"}], "isError": True}
        except Exception as e:
            traceback.print_exc(file=sys.stderr)
            result = {"content": [{"type": "text", "text": f"internal error: {e}"}], "isError": True}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            resp = handle(json.loads(line))
        except json.JSONDecodeError:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
