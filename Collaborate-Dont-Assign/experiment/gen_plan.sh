#!/usr/bin/env bash
# Generate Joint Plans: Central, Independent, SMART-LLM, LaMMA-P, CDA for one task (or several).
# Results are saved in results/final/run{RUN}/{N}robot/{KIND}/task{T}/ (baseline_*.json, ours_cda.json).
# An existing result is copied to <name>.json.bak first, then overwritten.
# Usage (from experiment/):
#   bash gen_plan.sh RUN KIND TASK N [METHODS]
#   bash gen_plan.sh 1 abstract 1 4              # run1, abstract task1, 4 robots, all five methods
#   bash gen_plan.sh 1 simple 1 2                # run1, simple task1, 2 robots
#   bash gen_plan.sh 1 abstract 1,2,3 4          # several tasks
#   bash gen_plan.sh 1 abstract all 6            # task1~10
#   bash gen_plan.sh 1 abstract 1 4 cda          # only some methods: cda,central,independent,smart_llm,lamma_p
#   DRY=1 bash gen_plan.sh 1 abstract 1 4        # no API call (inputs only), nothing is overwritten
# Key: OPENAI_API_KEY if set, else ../LaMMA-P/api_key.txt (Central / Independent read that file).
# Images: image/downscale/ (set IMAGE_SET=upscale to use the other set). LaMMA-P needs Fast Downward built.
set -u
cd "$(dirname "$0")"
PY="../.venv/bin/python"
if [ $# -lt 4 ] || [ $# -gt 5 ]; then
  echo "usage: bash gen_plan.sh RUN KIND(abstract|simple) TASK(1|1,2,3|all) N(2|4|6) [METHODS]" >&2
  echo "  e.g. bash gen_plan.sh 1 abstract 1 4" >&2
  exit 2
fi
RUN="$1"; KIND="$2"; TASK="$3"; N="$4"; WHICH="${5:-all}"
case "$KIND" in abstract|simple) ;; *) echo "KIND must be abstract or simple, got '$KIND'" >&2; exit 2;; esac
case "$N" in 2|4|6|8) ;; *) echo "N must be 2, 4, 6 or 8, got '$N'" >&2; exit 2;; esac
if [ "$TASK" = "all" ]; then TASKS="1 2 3 4 5 6 7 8 9 10"; else TASKS="${TASK//,/ }"; fi
if [ "$WHICH" = "all" ]; then METHODS="central independent smart_llm lamma_p cda"; else METHODS="${WHICH//,/ }"; fi
for m in $METHODS; do
  case "$m" in central|independent|smart_llm|lamma_p|cda) ;; *) echo "unknown method '$m' (central, independent, smart_llm, lamma_p, cda)" >&2; exit 2;; esac
done
DRYFLAG=""; [ "${DRY:-0}" = "1" ] && DRYFLAG="--dry-run"
if [ -z "$DRYFLAG" ] && [ -z "${OPENAI_API_KEY:-}" ] && [ ! -f ../LaMMA-P/api_key.txt ]; then
  echo "OPENAI_API_KEY is not set. Run: export OPENAI_API_KEY=..." >&2
  exit 1
fi
LOG="gen_plan.log"
echo "=== start $(date '+%F %T') run${RUN} ${KIND} tasks=[$TASKS] n=${N} methods=[$METHODS] ${DRYFLAG}" | tee -a "$LOG"

file_of() { [ "$1" = "cda" ] && echo "ours_cda" || echo "baseline_$1"; }

for t in $TASKS; do
  dir="results/final/run${RUN}/${N}robot/${KIND}/task${t}"
  for m in $METHODS; do                          # one at a time: LaMMA-P shares a work folder
    f="$(file_of "$m")"
    if [ -z "$DRYFLAG" ]; then
      for x in "$f.json" "${f}_io_log.json"; do
        [ -f "$dir/$x" ] && cp -p "$dir/$x" "$dir/$x.bak"
      done
    fi
    echo "--- task${t}_${KIND} n=${N} ${m}" | tee -a "$LOG"
    if [ "$m" = "cda" ]; then Q="--quiet"; else Q=""; fi
    if "$PY" "run_${m}.py" --task "task${t}_${KIND}" --n-robots "$N" --run "$RUN" $Q $DRYFLAG >> "$LOG" 2>&1; then
      echo "    ok" | tee -a "$LOG"
    else
      echo "    FAILED (see $LOG)" | tee -a "$LOG"
    fi
  done
done
echo "=== done $(date '+%F %T')" | tee -a "$LOG"

[ -n "$DRYFLAG" ] && exit 0
# Joint Plans only (and a warning for empty ones)
"$PY" - "$RUN" "$KIND" "$N" "$METHODS" $TASKS <<'EOF'
import json, os, re, sys
run, kind, n, methods, *tasks = sys.argv[1:]
label = {"central": "Central", "independent": "Independent", "smart_llm": "SMART-LLM", "lamma_p": "LaMMA-P", "cda": "CDA (ours)"}
for t in tasks:
    for m in methods.split():
        f = "ours_cda" if m == "cda" else f"baseline_{m}"
        p = f"results/final/run{run}/{n}robot/{kind}/task{t}/{f}.json"
        print(f"\n[run{run} {kind} task{t} {n}robots] {label[m]}")
        if not os.path.exists(p):
            print("  (no result file)"); continue
        text = (json.load(open(p, encoding="utf-8"))["raw_result"].get("joint_plan_text") or "").strip()
        steps = len(re.findall(r"^\s*-\s*R\d+", text, re.M))
        print(re.sub(r"^### Joint Plan\s*\n", "", text))
        if steps == 0:
            print("  !! EMPTY plan (0 steps)")
EOF
