"""
experiment: CDA-re 실행 스크립트 (run_cda_stage.py와 같은 인터페이스).

    python run_cda.py --task task1_abstract --n-robots 4 --run 1
    python run_cda.py --task task1_abstract --n-robots 4 --mock      # API 없이 전체 흐름 확인
    python run_cda.py --task task1_abstract --dry-run                 # loader만 확인
    python run_cda.py --task task1_abstract --testing                 # results/final/testing/에 저장

CDA-re 폴더 이름에 하이픈이 있어 패키지로 import할 수 없으므로, 그 폴더를 sys.path에 넣고
모듈을 직접 import한다. deadline은 LLM에 따로 주지 않고 결과 config에만 기록한다.
"""
import argparse
import asyncio
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CDA_DIR = os.path.join(HERE, "..", "CDA-re")
sys.path.insert(0, HERE)
sys.path.insert(0, CDA_DIR)

from loader import (load_all, build_cda_task_config, log_usage_from_metrics,  # noqa: E402
                    save_method_raw_result, final_task_dir, fp_to_room_type)

parser = argparse.ArgumentParser()
parser.add_argument("--task", required=True)
parser.add_argument("--model", default="gpt-4o")
parser.add_argument("--temperature", type=float, default=0.5, help="same default as the baselines")
parser.add_argument("--reasoning-effort", default="medium",
                    help="reasoning models only (gpt-5, o3, ...): they take this instead of temperature")
parser.add_argument("--deadline", type=int, default=20)
parser.add_argument("--n-robots", type=int, default=4, choices=[2, 3, 4, 6, 8])
parser.add_argument("--no-offer", action="store_true", help="ablation: Stage 2 does not see other offers")
parser.add_argument("--no-proposal", action="store_true", help="ablation: no Stage 3 LLM, code makes candidates")
parser.add_argument("--no-graph-llm", action="store_true", help="ablation: Stage 4 rules only, no Graph LLM")
parser.add_argument("--run", type=int, default=1)
parser.add_argument("--testing", action="store_true", help="results/final/testing/ 아래에 저장 (번호 run과 섞이지 않음)")
parser.add_argument("--mock", action="store_true", help="MockLLM: no API call, no cost")
parser.add_argument("--dry-run", action="store_true", help="loader만 테스트 (LLM 호출 없음)")
parser.add_argument("--quiet", action="store_true")
parser.add_argument("--out-dir", help="write only DIR/task<T>__<model>.json (no result folder, no io log, no usage log)")
args = parser.parse_args()
RUN = "testing" if args.testing else args.run

data = load_all()
if args.task not in data["tasks"]:
    raise SystemExit(f"알 수 없는 task: {args.task}")
task_entry = data["tasks"][args.task]
task_deadline = task_entry.get("deadline", args.deadline)
cfg_dict = build_cda_task_config(args.task, data, mode="multi_room", deadline_min=task_deadline,
                                 n_robots=args.n_robots)
task_rooms = [fp_to_room_type(fp) for fp in task_entry.get("rooms", {})]
if args.dry_run:
    print("✅ dry-run: loader 성공, API 호출 없음")
    sys.exit(0)

from core import SETTINGS, TaskConfig  # noqa: E402
from llm import MockLLM, OpenAILLM  # noqa: E402
from pipeline import run_pipeline  # noqa: E402

config = TaskConfig.from_loader(cfg_dict, rooms=task_rooms)
print(f"📋 Task: {args.task}  (robots: {len(config.robots)}, model: {'mock' if args.mock else args.model})")

if args.mock:
    llm = MockLLM()
else:
    api_key_path = os.path.join(HERE, "..", "LaMMA-P", "api_key.txt")
    if not os.environ.get("OPENAI_API_KEY"):
        if os.path.exists(api_key_path):
            os.environ["OPENAI_API_KEY"] = open(api_key_path).read().strip()
        else:
            raise SystemExit("OPENAI_API_KEY 환경변수가 없고 api_key.txt도 없습니다.")
    llm = OpenAILLM(model=args.model, temperature=args.temperature, reasoning_effort=args.reasoning_effort)

_t0 = time.time()
result = asyncio.run(run_pipeline(config, llm, share_offers=not args.no_offer,
                                  use_edge_proposal=not args.no_proposal,
                                  use_graph_llm=not args.no_graph_llm, verbose=not args.quiet))
result["metrics"]["wall_time_sec"] = round(time.time() - _t0, 1)
print("\n✅ 완료\n")
print(result["joint_plan_text"])

result_record = {
    "task_n": args.task,
    "mode": "multi_room",
    "model": "mock" if args.mock else args.model,
    "task_text": cfg_dict["task"],
    "joint_plan_text": result["joint_plan_text"],
    "joint_plan_full": result["joint_plan_full"],
    "offers": result["offers"],
    "local_plans": result["local_plans"],
    "proposal": result["proposal"],
    "graph": result["graph"],
    "report": result["report"],
    "events": result["events"],
    "metrics": result["metrics"],
    "config": {
        "share_offers": not args.no_offer,
        "use_edge_proposal": not args.no_proposal,
        "use_graph_llm": not args.no_graph_llm,
        "deadline_min": cfg_dict["deadline_min"],
    },
    # same shape as the baselines' "settings"
    "settings": {"model": "mock" if args.mock else args.model, "temperature": args.temperature,
                 "image_detail": SETTINGS["image_detail"],
                 **({"reasoning_effort": args.reasoning_effort, "temperature": None}
                    if not args.mock and llm.is_reasoning else {})},
}

suffix = ("_no_offer" if args.no_offer else "") + ("_no_proposal" if args.no_proposal else "") \
    + ("_no_graph_llm" if args.no_graph_llm else "") + ("_mock" if args.mock else "")
# another model than the default: its own file (ours_cda__gpt-5.json), same shape as ours_cda.json
model_tag = "" if args.mock or args.model == parser.get_default("model") else "__" + args.model.replace("/", "-")
if args.out_dir:
    os.makedirs(args.out_dir, exist_ok=True)
    out_path = os.path.join(args.out_dir, f"{args.task}__{args.model.replace('/', '-')}.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({"raw_result": result_record}, f, ensure_ascii=False)
    print(f"📁 저장(임시): {out_path}")
    sys.exit(0)
if model_tag:
    task_dir = final_task_dir(args.task, n_robots=args.n_robots, run=RUN)
    out_path = os.path.join(task_dir, f"ours_cda{suffix}{model_tag}.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({"method": "cda", "task_n": args.task, "raw_result": result_record, "llm_judge": None},
                  f, ensure_ascii=False, indent=2)
    io_log_path = os.path.join(task_dir, f"ours_cda{suffix}{model_tag}_io_log.json")
elif suffix:
    task_dir = final_task_dir(args.task, n_robots=args.n_robots, run=RUN)
    out_path = os.path.join(task_dir, f"ours_cda{suffix}.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result_record, f, ensure_ascii=False, indent=2)
    io_log_path = os.path.join(task_dir, f"ours_cda{suffix}_io_log.json")
else:
    out_path = save_method_raw_result(args.task, "cda", result_record, n_robots=args.n_robots, run=RUN)
    io_log_path = os.path.join(os.path.dirname(out_path), "ours_cda_io_log.json")
with open(io_log_path, "w", encoding="utf-8") as f:
    json.dump(llm.io_log, f, ensure_ascii=False, indent=2)
print(f"\n📋 IO 로그: {io_log_path}")

if not args.mock:
    log_usage_from_metrics("cda", args.task, result["metrics"])
print(f"📁 저장: {out_path}")
