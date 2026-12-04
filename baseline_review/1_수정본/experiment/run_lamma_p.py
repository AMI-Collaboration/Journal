"""
LaMMA-P 베이스라인 (입력을 다른 방법과 똑같이 맞춘 버전).

1) 다른 방법과 같은 입력을 만든다 (external_inputs.build_external_input):
   태스크 문장, 로봇(방·고정 여부·같은 능력 문장·skill 이름), 로봇별 사진 2장 + 안 보이는 물건.
2) LaMMA-P/scripts/pddlrun_cda.py를 실행한다 (원본 모듈을 그대로 불러 쓰고, 입력만 교체).
3) 결과(분해·할당·최종 PDDL 계획)를 공통 Joint Plan 형식으로 변환한다 (convert_to_joint_plan.convert_plan).

사용법:
    python run_lamma_p.py --task task1_abstract --n-robots 4 --run 1
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from loader import load_all, save_method_raw_result  # noqa: E402
from external_inputs import build_external_input  # noqa: E402
from joint_plan_format import warn_missing_images  # noqa: E402

LAMMA_P_DIR = os.path.abspath(os.path.join(HERE, "..", "LaMMA-P"))

parser = argparse.ArgumentParser()
parser.add_argument("--task", required=True)
parser.add_argument("--gpt-version", default="gpt-4o")
parser.add_argument("--temperature", type=float, default=0.5)
parser.add_argument("--run", type=int, default=1)
parser.add_argument("--n-robots", type=int, default=4)
parser.add_argument("--python", default=sys.executable, help="LaMMA-P를 돌릴 파이썬 (기본: 지금 파이썬)")
parser.add_argument("--dry-run", action="store_true", help="API 호출 없이 입력 파일만 만들고 확인")
args = parser.parse_args()

data = load_all()
if args.task not in data["tasks"]:
    raise SystemExit(f"알 수 없는 task: {args.task}")

inp = build_external_input(args.task, data, args.n_robots)
agents = inp.pop("_agents")
print(f"📋 Task: {args.task}  (robots: {len(inp['robots'])}, model: {args.gpt_version})")
missing = warn_missing_images(agents)

in_dir = os.path.join(LAMMA_P_DIR, "data", "cda_inputs")
os.makedirs(in_dir, exist_ok=True)
in_path = os.path.join(in_dir, f"{args.task}_n{args.n_robots}_run{args.run}.json")
with open(in_path, "w", encoding="utf-8") as f:
    json.dump(inp, f, ensure_ascii=False, indent=2)
print(f"✅ 입력 저장: {in_path}")
for r in inp["robots"]:
    print(f"  {r['name']} ({r['room']}, {'mobile' if r['mobile'] else 'fixed'}): {r['skills']}")

if args.dry_run:
    print("✅ dry-run: API 호출 없음")
    sys.exit(0)

cmd = [args.python, "scripts/pddlrun_cda.py", "--input", in_path,
       "--gpt-version", args.gpt_version, "--temperature", str(args.temperature)]
print(f"🚀 실행: {' '.join(cmd)} (cwd={LAMMA_P_DIR})")
_t0 = time.time()
proc = subprocess.run(cmd, cwd=LAMMA_P_DIR, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
wall_time = time.time() - _t0
out = proc.stdout or ""
print(out)
if proc.returncode != 0:
    raise SystemExit(f"⚠️ LaMMA-P 실행이 비정상 종료됨 (code={proc.returncode})")

m_folder = re.search(r"\[LOG_FOLDER\] (.+)", out)
m_tok = re.search(r"\[TOKEN_USAGE\] prompt=(\d+) completion=(\d+) total=\d+ calls=(\d+) calls_with_images=(\d+)", out)
if not m_folder:
    raise SystemExit("⚠️ 로그 폴더를 찾지 못함")
folder = m_folder.group(1).strip()

result_record = {
    "task_n": args.task, "method": "lamma_p", "task_text": inp["task"],
    "input_file": in_path, "log_folder": folder,
    "settings": {"model": args.gpt_version, "temperature": args.temperature, "image_detail": "low"},
    "missing_images": missing,
    "metrics": {"wall_time_sec": wall_time,
                "prompt_tokens": int(m_tok.group(1)) if m_tok else 0,
                "completion_tokens": int(m_tok.group(2)) if m_tok else 0,
                "llm_calls": int(m_tok.group(3)) if m_tok else 0,
                "llm_calls_with_images": int(m_tok.group(4)) if m_tok else 0},
}
for fname in ["log.txt", "decomposed_plan.py", "allocated_plan.py", "code_plan.py", "combined_plan.py",
              "code_planpddl.py", "validated_plan.py"]:
    fpath = os.path.join(folder, fname)
    if os.path.exists(fpath):
        with open(fpath, encoding="utf-8") as f:
            result_record[fname.replace(".", "_")] = f.read()

# 공통 Joint Plan 형식으로 변환 (변환 비용은 metrics["convert_*"]에 따로)
from convert_to_joint_plan import convert_plan, openai_client  # noqa: E402

print("🔄 공통 Joint Plan 형식으로 변환 중...")
text, steps, conv_metrics, conv_raw = convert_plan(
    openai_client(), inp["task"], result_record.get("decomposed_plan_py", ""),
    result_record.get("allocated_plan_py", ""), result_record.get("code_planpddl_py", ""), args.gpt_version)
result_record["joint_plan_text"] = text
result_record["parsed_steps"] = steps
result_record["convert_raw_output"] = conv_raw
result_record["metrics"].update(conv_metrics)
print("\n" + text)

if args.task.startswith("mat_"):
    results_dir = os.path.join(HERE, "results", "matthor")
    os.makedirs(results_dir, exist_ok=True)
    out_path = os.path.join(results_dir, f"{args.task}_lamma_p_result.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result_record, f, ensure_ascii=False, indent=2)
else:
    out_path = save_method_raw_result(args.task, "lamma_p", result_record, n_robots=args.n_robots, run=args.run)
print(f"\n📁 저장: {out_path}")
