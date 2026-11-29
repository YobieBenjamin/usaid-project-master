#!/usr/bin/env bash
# One command: ./run.sh            -> full build into ./output (self-validating)
#              ./run.sh --publish  -> full build, then publish results to GitHub
# Any other flags are passed to usaid_pipeline.py (see: ./run.sh --help)
set -euo pipefail
cd "$(dirname "$0")"

PUBLISH=0; ARGS=()
for a in "$@"; do
  if [[ "$a" == "--publish" ]]; then PUBLISH=1; else ARGS+=("$a"); fi
done

if [[ ! -x .venv/bin/python ]]; then
  echo "Setting up Python environment (.venv)..."
  if command -v uv >/dev/null 2>&1; then uv venv -q .venv
  else python3 -m venv .venv; fi
fi
if ! .venv/bin/python -c "import duckdb, rapidfuzz, requests, openpyxl, country_converter" 2>/dev/null; then
  if command -v uv >/dev/null 2>&1; then uv pip install -q --python .venv/bin/python -r requirements.txt
  else .venv/bin/python -m pip install -q --upgrade pip && .venv/bin/python -m pip install -q -r requirements.txt; fi
fi

.venv/bin/python usaid_pipeline.py "${ARGS[@]+"${ARGS[@]}"}"

if [[ $PUBLISH == 1 ]]; then ./publish.sh; fi
