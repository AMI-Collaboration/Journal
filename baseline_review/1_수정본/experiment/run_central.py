"""
Central(완전 중앙집중형) 베이스라인.

LLM 한 번 호출로 Joint Plan 전체를 만든다. 중앙 LLM은 모든 로봇의 방·능력·사진·안 보이는 물건을
한꺼번에 보고, 누가 무엇을 언제 할지(협업 포함)를 직접 정한다.
- 입력 정보는 CDA와 같다 (능력 문장, 로봇별 사진 2장, 안 보이는 물건). deadline은 태스크 문장에만 있다.
- 사진은 CDA와 같은 방식(원본 + detail "low")으로 보낸다.
- 단계 수 제한, 예시(few-shot), CoT는 없다.
- 출력은 공통 Joint Plan 형식([t=...], 태그). LLM 출력을 joint_plan_format.normalize로 정리해 저장한다.

사용법:
    python run_central.py --task task1_abstract --n-robots 4 --run 1
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from loader import load_all, build_agent_inputs, log_usage, save_method_raw_result  # noqa: E402
from joint_plan_format import (FORMAT_SPEC, hidden_text, image_part, normalize, robot_line,  # noqa: E402
                               warn_missing_images)

parser = argparse.ArgumentParser()
parser.add_argument("--task", required=True)
parser.add_argument("--mode", default="multi_room", choices=["multi_room", "single_room"])
parser.add_argument("--gpt-version", default="gpt-4o")
parser.add_argument("--temperature", type=float, default=0.5)
parser.add_argument("--run", type=int, default=1)
parser.add_argument("--n-robots", type=int, default=4)
parser.add_argument("--dry-run", action="store_true", help="API 호출 없이 프롬프트와 사진만 확인")
args = parser.parse_args()

data = load_all()
if args.task not in data["tasks"]:
    raise SystemExit(f"알 수 없는 task: {args.task}")

task_text = data["tasks"][args.task]["task"]
agents = build_agent_inputs(args.task, data, mode=args.mode, n_robots=args.n_robots)

CENTRAL_PROMPT = """You are a central planner that controls a team of robots in a home.
You see the observations of ALL robots and decide everything yourself: which robot does what, when,
and how the robots work together.

## Task
{task_text}

## Robots
{robots}

## Observations
For each robot, the images below show what that robot sees in its room.
Objects that are not visible in the images (for example inside a closed cabinet) are listed here:
{hidden}

Write ONE complete joint plan for the whole team that accomplishes the task.

{format_spec}
"""

robots_block = "\n".join(robot_line(label, info) for label, info in agents.items())
hidden_block = "\n".join(f"- {label} ({info['room_type'].replace('_', ' ')}):\n{hidden_text(info)}"
                         for label, info in agents.items())
prompt = CENTRAL_PROMPT.format(task_text=task_text, robots=robots_block, hidden=hidden_block,
                               format_spec=FORMAT_SPEC)

# 텍스트 + 로봇별 사진 (사진 앞에 누구 시점인지 라벨을 붙인다)
content = [{"type": "text", "text": prompt}]
for label, info in agents.items():
    parts = [p for p in (image_part(path) for path in info["images"]) if p]
    if parts:
        content.append({"type": "text", "text": f"Images from {label} ({info['room_type'].replace('_', ' ')}):"})
        content += parts

print(f"📋 Task: {args.task}  (robots: {len(agents)}, mode: {args.mode}, model: {args.gpt_version})")
missing = warn_missing_images(agents)

if args.dry_run:
    print("\n----- prompt -----\n" + prompt)
    print(f"사진 {sum(1 for c in content if c['type'] == 'image_url')}장 첨부")
    print("✅ dry-run: API 호출 없음")
    sys.exit(0)

from openai import OpenAI  # noqa: E402

api_key = os.environ.get("OPENAI_API_KEY")
if not api_key:
    api_key = open(os.path.join(HERE, "..", "LaMMA-P", "api_key.txt")).read().strip()
client = OpenAI(api_key=api_key)

print("🔄 중앙 LLM이 Joint Plan 생성 중...")
_t0 = time.time()
response = client.chat.completions.create(
    model=args.gpt_version, temperature=args.temperature,
    messages=[{"role": "user", "content": content}],
)
wall_time = time.time() - _t0
log_usage("central", args.task, response)

raw_plan = (response.choices[0].message.content or "").strip()
joint_plan, steps = normalize(raw_plan)
if not steps:
    print("  ⚠️  출력에서 [t=...] / 태그 형식의 줄을 하나도 읽지 못해 원문을 그대로 저장합니다.")

print("\n✅ 완료\n")
print(joint_plan)

usage = response.usage
result_record = {
    "task_n": args.task, "method": "central", "mode": args.mode,
    "task_text": task_text,
    "joint_plan_text": joint_plan,
    "raw_llm_output": raw_plan,
    "parsed_steps": steps,
    "settings": {"model": args.gpt_version, "temperature": args.temperature, "image_detail": "low"},
    "missing_images": missing,
    "metrics": {"wall_time_sec": wall_time,
                "prompt_tokens": usage.prompt_tokens if usage else 0,
                "completion_tokens": usage.completion_tokens if usage else 0,
                "llm_calls": 1},
}

if args.task.startswith("mat_"):
    results_dir = os.path.join(HERE, "results", "matthor")
    os.makedirs(results_dir, exist_ok=True)
    out_path = os.path.join(results_dir, f"{args.task}_central_result.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result_record, f, ensure_ascii=False, indent=2)
else:
    out_path = save_method_raw_result(args.task, "central", result_record, n_robots=args.n_robots, run=args.run)
print(f"\n📁 저장: {out_path}")
