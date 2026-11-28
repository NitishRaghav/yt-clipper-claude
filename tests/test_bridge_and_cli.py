import json, subprocess
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from app import bridge, claude_cli
from app.main import app

client = TestClient(app)  # no context manager: the worker thread does not start


def test_subscription_env_strips_api_credentials(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-leak")
    monkeypatch.setenv("CLAUDE_CODE_USE_BEDROCK", "1")
    env = claude_cli.subscription_env({"X": "1"})
    assert "ANTHROPIC_API_KEY" not in env and "CLAUDE_CODE_USE_BEDROCK" not in env
    assert env["X"] == "1" and env["PATH"].startswith("/opt/homebrew/bin")


def test_run_builds_command_and_parses(monkeypatch):
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"], seen["env"] = cmd, kw["env"]
        return SimpleNamespace(returncode=0, stdout=json.dumps({"result": "hi", "usage": {}}), stderr="")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-x")
    monkeypatch.setattr(subprocess, "run", fake_run)
    text, raw = claude_cli.run("p", model="opus", allowed_tools=["mcp__clipper"], mcp_config="/m.json")
    assert text == "hi"
    cmd = seen["cmd"]
    assert cmd[1:4] == ["-p", "--output-format", "json"]
    assert ["--model", "opus"] == cmd[cmd.index("--model"):cmd.index("--model") + 2]
    assert "--strict-mcp-config" in cmd and cmd[cmd.index("--allowedTools") + 1] == "mcp__clipper"
    assert "ANTHROPIC_API_KEY" not in seen["env"]


@pytest.mark.parametrize("out,match", [
    (SimpleNamespace(returncode=1, stdout="", stderr="not logged in"), "not logged in"),
    (SimpleNamespace(returncode=0, stdout="garbage", stderr=""), "non-JSON"),
    (SimpleNamespace(returncode=0, stdout=json.dumps({"is_error": True, "result": "limit"}), stderr=""), "limit"),
])
def test_run_errors(monkeypatch, out, match):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: out)
    with pytest.raises(RuntimeError, match=match):
        claude_cli.run("p")


def test_flatten_and_json_prompt():
    req = bridge.ChatRequest(messages=[
        {"role": "system", "content": "be terse"},
        {"role": "user", "content": [{"type": "text", "text": "score this"}, {"type": "image_url", "image_url": {}}]}],
        response_format={"type": "json_schema", "json_schema": {"schema": {"type": "object"}}})
    p = bridge.build_prompt(req)
    assert "[SYSTEM]\nbe terse" in p and "[USER]\nscore this" in p
    assert "ONLY valid JSON" in p and '{"type": "object"}' in p


def test_strip_fences():
    assert bridge.strip_fences('```json\n{"a":1}\n```') == '{"a":1}'
    assert bridge.strip_fences('{"a":1}') == '{"a":1}'


def test_chat_endpoint_openai_shape(monkeypatch):
    monkeypatch.setattr(claude_cli, "run", lambda *a, **k: ('```json\n{"ok":true}\n```',
                                                            {"usage": {"input_tokens": 5, "output_tokens": 2}}))
    r = client.post("/llm/v1/chat/completions", json={
        "model": "x", "messages": [{"role": "user", "content": "hi"}], "response_format": {"type": "json_object"}})
    assert r.status_code == 200
    body = r.json()
    assert body["object"] == "chat.completion"
    assert body["choices"][0]["message"]["content"] == '{"ok":true}'
    assert body["usage"]["total_tokens"] == 7


def test_chat_endpoint_error_is_502(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("usage limit")
    monkeypatch.setattr(claude_cli, "run", boom)
    r = client.post("/llm/v1/chat/completions", json={"messages": [{"role": "user", "content": "hi"}]})
    assert r.status_code == 502 and "usage limit" in r.json()["detail"]


def test_models_endpoint():
    assert client.get("/llm/v1/models").json()["data"][0]["id"] == "claude-code"
