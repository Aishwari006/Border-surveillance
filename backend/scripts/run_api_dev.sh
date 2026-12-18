#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
export PYTHONPATH="$(pwd)${PYTHONPATH:+:$PYTHONPATH}"
: "${DB_TARGET:=docker}"
export DB_TARGET
exec python -m uvicorn app.main:app --host 0.0.0.0 --port "${API_PORT:-8000}" --reload
