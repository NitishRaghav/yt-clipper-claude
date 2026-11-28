"""Run Claude Code headlessly on the logged-in subscription (never an API key)."""
import json, os, shutil, subprocess

CLAUDE = shutil.which("claude") or "/opt/homebrew/bin/claude"
# Any of these makes Claude Code bill an API account instead of the subscription.
_API_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX")


def subscription_env(extra=None):
    env = {k: v for k, v in os.environ.items() if k not in _API_ENV}
    env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:" + env.get("PATH", "/usr/bin:/bin")
    env.update(extra or {})
    return env


def run(prompt, *, model="", allowed_tools=None, mcp_config=None, cwd=None, timeout=900, extra_args=()):
    """Run `claude -p` and return (result_text, raw_json). Raises RuntimeError on failure."""
    cmd = [CLAUDE, "-p", "--output-format", "json"]
    if model:
        cmd += ["--model", model]
    if mcp_config:
        cmd += ["--mcp-config", str(mcp_config), "--strict-mcp-config"]
    cmd += ["--allowedTools", ",".join(allowed_tools or [])]
    cmd += list(extra_args)
    r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=timeout,
                       env=subscription_env(), cwd=cwd)
    if r.returncode != 0:
        raise RuntimeError("claude failed: " + (r.stderr or r.stdout)[-800:])
    try:
        raw = json.loads(r.stdout)
    except json.JSONDecodeError:
        raise RuntimeError("claude returned non-JSON output: " + r.stdout[-400:])
    if raw.get("is_error"):
        raise RuntimeError("claude error: " + str(raw.get("result"))[-800:])
    return raw.get("result", ""), raw
