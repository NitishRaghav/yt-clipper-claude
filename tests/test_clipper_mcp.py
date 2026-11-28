import json
from app import clipper_mcp as M


def call(method, params=None, mid=1):
    return M.handle({"jsonrpc": "2.0", "id": mid, "method": method, "params": params or {}})


def test_initialize_echoes_protocol_version():
    r = call("initialize", {"protocolVersion": "2025-03-26"})
    assert r["result"]["protocolVersion"] == "2025-03-26"
    assert r["result"]["serverInfo"]["name"] == "clipper"


def test_notifications_get_no_response():
    assert M.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_tools_list_has_all_tools_without_functions():
    tools = call("tools/list")["result"]["tools"]
    assert {t["name"] for t in tools} == {"get_job", "report_progress", "register_clip",
                                          "finish_job", "list_clips", "youtube_upload"}
    assert all("fn" not in t and "inputSchema" in t for t in tools)


def test_tools_call_success(source):
    sid = source()
    r = call("tools/call", {"name": "get_job", "arguments": {"job_id": sid}})
    assert json.loads(r["result"]["content"][0]["text"])["id"] == sid
    assert "isError" not in r["result"]


def test_tools_call_tool_error_is_reported_not_raised():
    r = call("tools/call", {"name": "get_job", "arguments": {"job_id": 424242}})
    assert r["result"]["isError"] and "not found" in r["result"]["content"][0]["text"]


def test_tools_call_bad_arguments():
    r = call("tools/call", {"name": "get_job", "arguments": {"wrong": 1}})
    assert r["result"]["isError"] and "bad arguments" in r["result"]["content"][0]["text"]


def test_unknown_tool_and_method():
    assert call("tools/call", {"name": "rm_rf"})["error"]["code"] == -32602
    assert call("resources/list")["error"]["code"] == -32601
