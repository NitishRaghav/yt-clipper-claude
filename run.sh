#!/bin/zsh
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:$PATH"
# Use 0.0.0.0 to reach the dashboard from other devices on your LAN (no auth yet!)
exec .venv/bin/uvicorn app.main:app --host "${CLIPPER_HOST:-127.0.0.1}" --port "${CLIPPER_PORT:-8787}"
