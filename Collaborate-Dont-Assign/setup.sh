#!/usr/bin/env bash
# One-time setup after `git clone` (macOS, or Ubuntu/WSL2).
#   bash setup.sh                  # venv + Python packages + Fast Downward build (LaMMA-P)
#   bash setup.sh --no-downward    # skip the Fast Downward build (then run without LaMMA-P)
set -eu
cd "$(dirname "$0")"

PYBIN="$(command -v python3.12 || command -v python3 || true)"
if [ -z "$PYBIN" ]; then echo "python3 not found. Install Python 3.12." >&2; exit 1; fi
echo "Using $PYBIN ($("$PYBIN" --version))"

if [ ! -x .venv/bin/python ]; then
  "$PYBIN" -m venv .venv
fi
.venv/bin/python -m pip install --upgrade pip >/dev/null
.venv/bin/python -m pip install -r requirements.txt

if [ "${1:-}" != "--no-downward" ]; then
  for t in g++ cmake make; do
    command -v "$t" >/dev/null || { echo "$t not found. Ubuntu: sudo apt install build-essential cmake | macOS: xcode-select --install && brew install cmake. Or: bash setup.sh --no-downward" >&2; exit 1; }
  done
  (cd LaMMA-P/downward && ../../.venv/bin/python build.py)
fi

echo
echo "Setup finished. Next:"
echo "  1) API keys (never committed):"
echo "       export OPENAI_API_KEY=...     # CDA and the baselines"
echo "       export GEMINI_API_KEY=...     # judge only"
echo "  2) Check without any API call:"
echo "       cd experiment && DRY=1 bash gen_plan.sh 1 abstract 1 4"
echo "  3) Real run:  bash gen_plan.sh 1 abstract 1 4      then   bash judge_task.sh 1 abstract 1 4"
[ -x LaMMA-P/downward/builds/release/bin/downward ] || echo "  (Fast Downward not built, so LaMMA-P will fail. Run: bash setup.sh)"
