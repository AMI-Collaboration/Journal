"""
LaMMA-P 베이스라인 (LaMMA-P 원래 입력 그대로): run_lamma_p.py와 달리 입력을 다른 방법에 맞추지 않는다.

1) MatThor task에 대응하는 공식 기록(LaMMA-P data/final_test)을 찾는다 (ai2thor_sim/matthor_eval/gt.py의 대응표).
   task 문장, 공식 로봇 목록(resources/robots.py), 장면의 물체 목록(AI2-THOR)을 원본 그대로 쓴다. 사진 없음, temperature 0.
2) LaMMA-P/scripts/pddlrun_official.py를 실행한다 (원본 모듈을 그대로 부른다).
3) 결과를 공통 Joint Plan 형식으로 변환한다 (run_lamma_p.py와 같은 convert_plan).

물체 목록 파일은 미리 만들어 둔다 (AI2-THOR가 있는 파이썬으로): python LaMMA-P/scripts/dump_objects.py 15 303 414

사용법:
    python run_lamma_p_official.py --task mat_compound --run 10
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
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..", "ai2thor_sim", "matthor_eval")))
from loader import save_method_raw_result  # noqa: E402
import gt  # noqa: E402

LAMMA_P_DIR = os.path.abspath(os.path.join(HERE, "..", "LaMMA-P"))

parser = argparse.ArgumentParser()
parser.add_argument("--task", required=True)
parser.add_argument("--gpt-version", default="gpt-4o")
parser.add_argument("--run", type=int, default=10)
parser.add_argument("--n-robots", type=int, default=4, help="결과 폴더 이름용 (실제 로봇은 공식 기록의 목록)")
parser.add_argument("--python", default=sys.executable)
args = parser.parse_args()

records, mapping = gt.load()
m = mapping.get(args.task)
if not m or not m.get("gt_id"):
    raise SystemExit(f"공식 기록이 없는 task: {args.task}")
rec = records[m["gt_id"]]
record, floor_plan = rec["record"], rec["floor_plan"]
fp_num = int(re.search(r"(\d+)", str(floor_plan)).group(1))
print(f"📋 Task: {args.task}  <- {m['gt_id']} (FloorPlan{fp_num}, robot list {record['robot list']})")

in_dir = os.path.join(LAMMA_P_DIR, "data", "cda_inputs")
os.makedirs(in_dir, exist_ok=True)
run_id = f"{args.task}_official_run{args.run}"
test_file = os.path.join(in_dir, run_id + ".json")
with open(test_file, "w", encoding="utf-8") as f:
    f.write(json.dumps(record) + "\n")
objects_file = os.path.join(LAMMA_P_DIR, "data", "official_objects", f"FloorPlan{fp_num}.json")
if not os.path.exists(objects_file):
    raise SystemExit(f"물체 목록 파일이 없음: {objects_file} (dump_objects.py {fp_num})")

cmd = [args.python, "scripts/pddlrun_official.py", "--test-file", test_file, "--objects-file", objects_file,
       "--run-id", run_id, "--gpt-version", args.gpt_version]
print(f"🚀 실행: {' '.join(cmd)}")
_t0 = time.time()
proc = subprocess.run(cmd, cwd=LAMMA_P_DIR, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
wall_time = time.time() - _t0
out = proc.stdout or ""
print(out)
if proc.returncode != 0:
    raise SystemExit(f"⚠️ LaMMA-P 실행이 비정상 종료됨 (code={proc.returncode})")

m_folder = re.search(r"\[LOG_FOLDER\] (.+)", out)
m_tok = re.search(r"\[TOKEN_USAGE\] prompt=(\d+) completion=(\d+)", out)
m_rob = re.search(r"\[ROBOTS\] (.+)", out)
if not m_folder:
    raise SystemExit("⚠️ 로그 폴더를 찾지 못함")
folder = m_folder.group(1).strip()
robots = json.loads(m_rob.group(1)) if m_rob else []

result_record = {
    "task_n": args.task, "method": "lamma_p", "task_text": record["task"],
    "input_mode": "official", "official_gt_id": m["gt_id"], "official_robot_list": record["robot list"],
    "robots": robots, "objects_file": objects_file, "input_file": test_file, "log_folder": folder,
    "settings": {"model": args.gpt_version, "temperature": 0, "images": False},
    "metrics": {"wall_time_sec": wall_time,
                "prompt_tokens": int(m_tok.group(1)) if m_tok else 0,
                "completion_tokens": int(m_tok.group(2)) if m_tok else 0},
}
for fname in ["log.txt", "decomposed_plan.py", "allocated_plan.py", "code_plan.py", "combined_plan.py",
              "code_planpddl.py", "validated_plan.py"]:
    fpath = os.path.join(folder, fname)
    if os.path.exists(fpath):
        with open(fpath, encoding="utf-8") as f:
            result_record[fname.replace(".", "_")] = f.read()

from convert_to_joint_plan import convert_plan, openai_client  # noqa: E402

print("🔄 공통 Joint Plan 형식으로 변환 중...")
text, steps, conv_metrics, conv_raw = convert_plan(
    openai_client(), record["task"], result_record.get("decomposed_plan_py", ""),
    result_record.get("allocated_plan_py", ""), result_record.get("code_planpddl_py", ""), args.gpt_version,
    method="lamma_p", robots=robots)
result_record["joint_plan_text"] = text
result_record["parsed_steps"] = steps
result_record["convert_raw_output"] = conv_raw
result_record["metrics"].update(conv_metrics)
print("\n" + text)

out_path = save_method_raw_result(args.task, "lamma_p", result_record, n_robots=args.n_robots, run=args.run)
print(f"\n📁 저장: {out_path}")
