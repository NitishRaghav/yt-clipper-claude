"""OpenAI-compatible /chat/completions endpoint backed by `claude -p` (subscription).

openshorts' moment picker speaks the OpenAI chat API (LLM_BASE_URL). Pointing it at
http://127.0.0.1:8787/llm/v1 routes those requests to Claude Code instead of Gemini,
with no API key anywhere.
"""
import threading, time, uuid
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from . import claude_cli, db

router = APIRouter(prefix="/llm/v1")
_slots = threading.Semaphore(2)  # protect subscription usage from parallel bursts


class ChatRequest(BaseModel):
    model: str | None = None
    messages: list[dict]
    response_format: dict | None = None
    temperature: float | None = None
    max_tokens: int | None = None


def flatten(messages):
    """OpenAI messages -> one prompt. Only text parts are supported (no images)."""
    out = []
    for m in messages:
        c = m.get("content")
        if isinstance(c, list):
            c = "\n".join(p.get("text", "") for p in c if p.get("type") == "text")
        out.append(f"[{m.get('role', 'user').upper()}]\n{c or ''}")
    return "\n\n".join(out)


def build_prompt(req: ChatRequest):
    prompt = flatten(req.messages)
    rf = (req.response_format or {}).get("type")
    if rf in ("json_object", "json_schema"):
        schema = (req.response_format.get("json_schema") or {}).get("schema")
        prompt += "\n\nReply with ONLY valid JSON, no prose and no code fences."
        if schema:
            import json
            prompt += "\nThe JSON must match this schema:\n" + json.dumps(schema)
    return prompt


def strip_fences(text):
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else ""
        t = t.rsplit("```", 1)[0]
    return t.strip()


@router.get("/models")
def models():
    return {"object": "list", "data": [{"id": "claude-code", "object": "model", "owned_by": "subscription"}]}


@router.post("/chat/completions")
def chat(req: ChatRequest):
    with _slots:
        try:
            text, raw = claude_cli.run(build_prompt(req), model=db.setting("claude_model"),
                                       allowed_tools=[], timeout=900)
        except Exception as e:
            raise HTTPException(502, str(e)[:500])
    if req.response_format:
        text = strip_fences(text)
    usage = raw.get("usage") or {}
    return {
        "id": "chatcmpl-" + uuid.uuid4().hex[:24],
        "object": "chat.completion",
        "created": int(time.time()),
        "model": req.model or "claude-code",
        "choices": [{"index": 0, "finish_reason": "stop",
                     "message": {"role": "assistant", "content": text}}],
        "usage": {"prompt_tokens": usage.get("input_tokens", 0),
                  "completion_tokens": usage.get("output_tokens", 0),
                  "total_tokens": usage.get("input_tokens", 0) + usage.get("output_tokens", 0)},
    }
