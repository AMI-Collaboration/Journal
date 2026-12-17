"""
Independent(독립형) 베이스라인.

1) 로봇마다 LLM 한 번씩(병렬): 자기 방 사진·안 보이는 물건·자기 능력만 보고, 다른 로봇과 소통하지
   않고 혼자 할 일을 순서 있는 step 목록으로 쓴다. 태그는 붙이지 않는다 (태그는 CDA에만 있다).
2) 합치기는 LLM 없이 코드로 한다. 로봇 간 의존 관계가 없으므로 로봇 안의 순서만 지키는 위상정렬이 되고,
   CDA와 같은 시간 규칙(step 하나 = t 한 칸)으로 k번째 step을 t=k-1에 놓는다.
- 입력 정보는 CDA Stage 1과 같다 (방, 이동 가능 여부, 능력 문장, 다른 로봇 목록, 사진, 안 보이는 물건).
  다른 로봇 목록은 참고용이고, 소통·요청·전달은 여전히 할 수 없다.
  deadline은 태스크 문장에만 있다. 사진은 CDA와 같은 방식(원본 + detail "low").
- 출력은 공통 Joint Plan 형식([t=...], 태그).

사용법:
    python run_independent.py --task task1_abstract --n-robots 4 --run 1
"""
import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from loader import load_all, build_agent_inputs, log_usage, save_method_raw_result  # noqa: E402
from joint_plan_format import (hidden_text, image_part, mobility_text, render, robot_line,  # noqa: E402
                               warn_missing_images)  # noqa: E402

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

AGENT_PROMPT = """You are robot {label} in the {room} of a home.
You work alone: you cannot communicate with, ask help from, or give things to any other robot.

## Task
{task_text}

## Your body (fixed facts)
- room: {room_id}
- {mobility}
- capability: {capability}

## Other robots (for reference)
{other_robots}

## Your observation
The attached image(s) show what you see in your room.
Objects that are not visible in the images (for example inside a closed cabinet):
{hidden}

Write your own plan: the steps YOU will do, in order, to contribute to the task.
Use only objects you can see or that are listed above, and only actions your capability allows.
Each step is one action that takes about one minute (the same time step as the other methods).

Return JSON only:
{{"steps": ["<one short English sentence>", "<one short English sentence>", ...]}}
"""


def make_prompt(label, info):
    others = "\n".join(robot_line(l, i) for l, i in agents.items() if l != label) or "(none)"
    return AGENT_PROMPT.format(label=label, room=info["room_type"].replace("_", " "), task_text=task_text,
                               room_id=info["room_type"], mobility=mobility_text(info),
                               capability=info["capability"], other_robots=others, hidden=hidden_text(info))


def plan_one(client, label, info):
    content = [{"type": "text", "text": make_prompt(label, info)}]
    content += [p for p in (image_part(path) for path in info["images"]) if p]
    r = client.chat.completions.create(
        model=args.gpt_version, temperature=args.temperature,
        response_format={"type": "json_object"},
        messages=[{"role": "user", "content": content}],
    )
    log_usage("independent", args.task, r)
    raw = (r.choices[0].message.content or "").strip()
    try:
        steps = json.loads(raw).get("steps", [])
    except json.JSONDecodeError:
        steps = []
    steps = [str(s).strip() for s in steps if str(s).strip()]
    return raw, steps, r.usage


def merge(step_lists: dict) -> list:
    """LLM 없이 합치기: 로봇 안의 순서만 지키고, k번째 step을 t=k-1에 놓는다."""
    out = []
    for label, steps in step_lists.items():
        for k, text in enumerate(steps):
            out.append({"t": k, "robot": label, "tag": None, "text": text})
    return out


print(f"📋 Task: {args.task}  (robots: {len(agents)}, mode: {args.mode}, model: {args.gpt_version})")
missing = warn_missing_images(agents)

if args.dry_run:
    for label, info in agents.items():
        print(f"\n----- {label} prompt -----\n" + make_prompt(label, info))
    print("✅ dry-run: API 호출 없음")
    sys.exit(0)

from openai import OpenAI  # noqa: E402

api_key = os.environ.get("OPENAI_API_KEY")
if not api_key:
    api_key = open(os.path.join(HERE, "..", "LaMMA-P", "api_key.txt")).read().strip()
client = OpenAI(api_key=api_key)

print("🔄 로봇별 플랜 생성 중 (병렬)...")
_t0 = time.time()
with ThreadPoolExecutor(max_workers=4) as pool:
    futures = {label: pool.submit(plan_one, client, label, info) for label, info in agents.items()}
    results = {label: f.result() for label, f in futures.items()}
wall_time = time.time() - _t0

raw_outputs = {label: res[0] for label, res in results.items()}
step_lists = {label: res[1] for label, res in results.items()}
for label, steps in step_lists.items():
    print(f"  - {label}: {len(steps)} steps" + ("  ⚠️ step을 읽지 못함" if not steps else ""))

steps = merge(step_lists)
joint_plan = render(steps)

print("\n✅ 완료\n")
print(joint_plan)

prompt_tokens = sum(res[2].prompt_tokens for res in results.values() if res[2])
completion_tokens = sum(res[2].completion_tokens for res in results.values() if res[2])
result_record = {
    "task_n": args.task, "method": "independent", "mode": args.mode,
    "task_text": task_text,
    "joint_plan_text": joint_plan,
    "plans": step_lists,
    "raw_llm_outputs": raw_outputs,
    "settings": {"model": args.gpt_version, "temperature": args.temperature, "image_detail": "low"},
    "missing_images": missing,
    "metrics": {"wall_time_sec": wall_time, "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens, "llm_calls": len(results)},
}

out_path = save_method_raw_result(args.task, "independent", result_record, n_robots=args.n_robots, run=args.run)
print(f"\n📁 저장: {out_path}")
