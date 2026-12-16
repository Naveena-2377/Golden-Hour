#!/usr/bin/env bash
# Starts api :8000, helper :5173, dashboard :5174. Ctrl-C stops all.
cd "$(dirname "$0")/.."
trap 'kill 0' EXIT
uvicorn api.main:app --reload --port 8000 &
pnpm --filter helper dev &
pnpm --filter dashboard dev &
wait
