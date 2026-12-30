#!/usr/bin/env bash
# Installs what's missing, then starts the API (:8000) and the app (:3000). Ctrl+C stops both.
set -e
cd "$(dirname "$0")"

if [ ! -f .env ]; then
  echo "Copy .env.example to .env and add your Anthropic API key first."
  exit 1
fi

[ -d venv ] || python3 -m venv venv
venv/bin/pip install -q -r requirements.txt
[ -d frontend/node_modules ] || (cd frontend && npm install)

venv/bin/uvicorn backend.api:app --port 8000 &
api=$!
trap 'kill $api 2>/dev/null' EXIT
cd frontend && npm run dev
