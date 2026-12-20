#!/usr/bin/env bash
# CDA with other LLM models, next to the default one (gpt-4o -> ours_cda.json, not touched here).
# Each model is saved in its own file: results/final/run{RUN}/{N}robot/{KIND}/task{T}/ours_cda__<model>.json
# Usage (from experiment/):
#   bash run_models.sh list                              # chat models this API key can use (no cost)
#   bash run_models.sh RUN KIND TASK N [MODELS]
#   bash run_models.sh 2 abstract 1 4                    # gpt-4o + default models at the same time; plans and a
#                                                        #   table are printed, NOTHING is saved (RUN is not used)
#   bash run_models.sh 2 abstract 1,2,3 4 "gpt-4.1 o3"   # chosen models
#   KEEP=1 bash run_models.sh 2 abstract 1 4             # save each model: ours_cda__<model>.json in the run folder
#   KEEP=1 JUDGE=1 bash run_models.sh 2 abstract 1 4     # ... and judge them (Gemini) -> judge_models.json
#   KEEP=1 SKIP_RUN=1 JUDGE=1 bash run_models.sh 2 abstract 1 4   # judge / table only, no new plans
# Reasoning models (gpt-5, o3, ...) take no temperature: EFFORT=low|medium|high (default medium).
# Key: OPENAI_API_KEY if set, else ../LaMMA-P/api_key.txt.
set -u
cd "$(dirname "$0")"
PY="../.venv/bin/python"
DEFAULT_MODELS="gpt-4.1 gpt-5.5 gpt-6.3-astra"

if [ "${1:-}" = "list" ]; then
  "$PY" - <<'PYEOF'
import os
from openai import OpenAI
key = os.environ.get("OPENAI_API_KEY") or open("../LaMMA-P/api_key.txt").read().strip()
skip = ("audio", "realtime", "tts", "transcribe", "search", "image", "embedding", "whisper", "dall", "moderation", "codex")
for m in sorted(x.id for x in OpenAI(api_key=key).models.list()):
    if m.startswith(("gpt-", "o1", "o3", "o4", "o5", "chatgpt")) and not any(s in m for s in skip):
        print(m)
PYEOF
  exit $?
fi
if [ $# -lt 4 ] || [ $# -gt 5 ]; then
  echo "usage: bash run_models.sh RUN KIND(abstract|simple) TASK(1|1,2,3|all) N(2|4|6) [\"MODEL MODEL ...\"]   |   bash run_models.sh list" >&2
  exit 2
fi
RUN="$1"; KIND="$2"; TASK="$3"; N="$4"; MODELS="${5:-$DEFAULT_MODELS}"
if [ "$TASK" = "all" ]; then TASKS="1 2 3 4 5 6 7 8 9 10"; else TASKS="${TASK//,/ }"; fi
LOG="gen_plan.log"

if [ "${KEEP:-0}" != "1" ]; then
  # default: compare only. gpt-4o and every model run at the same time, results go to a temporary
  # folder that is deleted at the end. Nothing is written under results/, gen_plan.log or usage_log.json.
  TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
  ALL="gpt-4o $MODELS"
  echo "running tasks=[$TASKS] n=${N} models=[$ALL] at the same time (nothing is saved) ..."
  for t in $TASKS; do
    for m in $ALL; do
      ( "$PY" run_cda.py --task "task${t}_${KIND}" --n-robots "$N" --model "$m" --reasoning-effort "${EFFORT:-medium}" \
          --quiet --out-dir "$TMP" > "$TMP/task${t}__${m}.log" 2>&1 \
          || echo "  FAILED task${t} ${m}: $(grep -v '^\s*$' "$TMP/task${t}__${m}.log" | tail -1)" ) &
    done
    wait
  done
  "$PY" - "$TMP" "$KIND" "$N" "$ALL" $TASKS <<'PYEOF'
import json, os, re, sys
tmp, kind, n, models, *tasks = sys.argv[1:]
head = ["makespan", "steps", "calls", "tokens", "sec", "held", "unresolved", "uncovered"]
for t in tasks:
    rows = []
    for model in models.split():
        p = f"{tmp}/task{t}_{kind}__{model}.json"
        if not os.path.exists(p):
            rows.append((model, None)); continue
        r = json.load(open(p, encoding="utf-8"))["raw_result"]
        text = (r.get("joint_plan_text") or "").strip()
        print(f"\n[{kind} task{t} {n}robots] CDA / {model}")
        print(re.sub(r"^### Joint Plan\s*\n", "", text))
        m, rep = r.get("metrics", {}), r.get("report", {})
        rows.append((model, [len(set(re.findall(r"^\[t=(\d+)\]", text, re.M))), len(re.findall(r"^\s*-\s*R\d+", text, re.M)),
                             m.get("llm_calls"), m.get("total_tokens"), m.get("wall_time_sec"),
                             len(rep.get("held") or []), len(rep.get("unresolved") or []), len(rep.get("uncovered") or [])]))
    print(f"\n== {kind} task{t}, {n} robots")
    print(f"{'model':14}" + "".join(f"{h:>11}" for h in head))
    for model, v in rows:
        print(f"{model:14}" + ("  (failed)" if v is None else "".join(f"{str(x):>11}" for x in v)))
PYEOF
  exit 0
fi

# ---- KEEP=1: save each model in the result folder (ours_cda__<model>.json), judge possible
if [ "${SKIP_RUN:-0}" != "1" ]; then
  echo "=== start $(date '+%F %T') run${RUN} ${KIND} tasks=[$TASKS] n=${N} cda models=[$MODELS]" | tee -a "$LOG"
  for t in $TASKS; do
    dir="results/final/run${RUN}/${N}robot/${KIND}/task${t}"
    for m in $MODELS; do
      for x in "ours_cda__${m}.json" "ours_cda__${m}_io_log.json"; do
        [ -f "$dir/$x" ] && cp -p "$dir/$x" "$dir/$x.bak"
      done
      echo "--- task${t}_${KIND} n=${N} cda ${m}" | tee -a "$LOG"
      if "$PY" run_cda.py --task "task${t}_${KIND}" --n-robots "$N" --run "$RUN" --model "$m" \
           --reasoning-effort "${EFFORT:-medium}" --quiet >> "$LOG" 2>&1; then
        echo "    ok" | tee -a "$LOG"
      else
        echo "    FAILED (see $LOG): $(tail -1 "$LOG")" | tee -a "$LOG"
      fi
    done
  done
  echo "=== done $(date '+%F %T')" | tee -a "$LOG"
fi

if [ "${JUDGE:-0}" = "1" ]; then
  SPECS="ours_cda=run${RUN}:ours_cda"
  for m in $MODELS; do SPECS="$SPECS ours_cda__${m}=run${RUN}:ours_cda__${m}"; done
  "$PY" judge_v19.py --kinds "$KIND" --tasks $TASKS --n-robots "$N" --reps "${REPS:-1}" \
    --out-per-task --judge-name judge_models.json --specs $SPECS 2>&1 | grep -E "^saved|rror|Traceback"
fi

# plans and one table: gpt-4o (ours_cda.json) and every model
"$PY" - "$RUN" "$KIND" "$N" "$MODELS" $TASKS <<'PYEOF'
import json, os, re, sys
run, kind, n, models, *tasks = sys.argv[1:]
files = [("gpt-4o", "ours_cda")] + [(m, f"ours_cda__{m}") for m in models.split()]
C = ["TF", "GF", "SC", "CQ"]
for t in tasks:
    d = f"results/final/run{run}/{n}robot/{kind}/task{t}"
    scores = {}
    if os.path.exists(f"{d}/judge_models.json"):
        for v in json.load(open(f"{d}/judge_models.json", encoding="utf-8")).values():
            for f, s in v.get("scores", {}).items():
                for c in C:
                    scores.setdefault(f, {}).setdefault(c, []).append(s[c])
    rows = []
    for model, f in files:
        p = f"{d}/{f}.json"
        if not os.path.exists(p):
            rows.append((model, None)); continue
        r = json.load(open(p, encoding="utf-8"))["raw_result"]
        text = (r.get("joint_plan_text") or "").strip()
        print(f"\n[run{run} {kind} task{t} {n}robots] CDA / {model}")
        print(re.sub(r"^### Joint Plan\s*\n", "", text))
        m, rep = r.get("metrics", {}), r.get("report", {})
        rows.append((model, [len(set(re.findall(r"^\[t=(\d+)\]", text, re.M))), len(re.findall(r"^\s*-\s*R\d+", text, re.M)),
                             m.get("llm_calls"), m.get("total_tokens"), m.get("wall_time_sec"),
                             len(rep.get("held") or []), len(rep.get("unresolved") or []), len(rep.get("uncovered") or [])]
                     + [round(sum(scores[f][c]) / len(scores[f][c]), 1) if f in scores else "-" for c in C]))
    head = ["makespan", "steps", "calls", "tokens", "sec", "held", "unresolved", "uncovered"] + C
    print(f"\n== run{run} {kind} task{t}, {n} robots")
    print(f"{'model':14}" + "".join(f"{h:>11}" for h in head))
    for model, v in rows:
        print(f"{model:14}" + ("  (no result file)" if v is None else "".join(f"{str(x):>11}" for x in v)))
PYEOF
