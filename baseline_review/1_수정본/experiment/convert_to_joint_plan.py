"""
LaMMA-P / SMART-LLM 결과(분해·할당·최종 코드/계획)를 공통 Joint Plan 형식([t=...], 태그)으로 바꾼다.

- 변환은 형식만 바꾸는 단계다: 행동을 더하거나 빼거나 바꾸지 않는다.
- 변환 LLM은 temperature 0으로 고정한다 (방법 자체가 아니라 후처리라서).
- 변환 토큰은 방법 자체의 비용과 섞지 않고 metrics["convert_*"]에 따로 기록한다.

run_smart_llm.py / run_lamma_p.py가 convert_plan()을 바로 부른다. 따로 다시 변환하고 싶을 때:
    python convert_to_joint_plan.py --task task1_abstract --method smart_llm --n-robots 4 --run 1
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from joint_plan_format import FORMAT_SPEC, normalize  # noqa: E402

CONVERT_PROMPT = """You are converting the output of a multi-robot planner into a standard Joint Plan format.
Only change the FORMAT. Do not add, remove, merge, or change any action, robot assignment, or object.

## Task
{task_text}

## Planner output: task decomposition
{decomposed}

## Planner output: robot allocation
{allocated}

## Planner output: final plan
{final_plan}

## How to convert
- Robot names: robot1 -> R1, robot2 -> R2, and so on.
- Write each concrete action of the final plan as one step, in plain English (not code or PDDL).
- A robot's actions keep their original order.
- Actions the planner runs in parallel (for example in separate threads, or assigned to different
  robots with no dependency) go at the same t. Actions that must wait for others go at a larger t.
- Use [LOCAL] unless the planner output explicitly has one robot hand an object to another robot
  ([PASS] for the giver, [RECEIVE] for the receiver) or explicitly has a robot work for another robot
  ([ASK_HELP] / [HELP]). Do not invent collaboration.

{format_spec}
"""


def convert_plan(client, task_text: str, decomposed: str, allocated: str, final_plan: str, model: str = "gpt-4o"):
    """반환: (공통 형식 텍스트, step 목록, metrics dict)."""
    prompt = CONVERT_PROMPT.format(task_text=task_text, decomposed=decomposed or "(none)",
                                   allocated=allocated or "(none)", final_plan=final_plan or "(none)",
                                   format_spec=FORMAT_SPEC)
    t0 = time.time()
    r = client.chat.completions.create(model=model, temperature=0.0,
                                       messages=[{"role": "user", "content": prompt}])
    raw = (r.choices[0].message.content or "").strip()
    text, steps = normalize(raw)
    usage = getattr(r, "usage", None)
    metrics = {"convert_wall_time_sec": time.time() - t0,
               "convert_prompt_tokens": usage.prompt_tokens if usage else 0,
               "convert_completion_tokens": usage.completion_tokens if usage else 0,
               "convert_llm_calls": 1}
    return text, steps, metrics, raw


def openai_client():
    from openai import OpenAI
    key = os.environ.get("OPENAI_API_KEY") or open(os.path.join(HERE, "..", "LaMMA-P", "api_key.txt")).read().strip()
    return OpenAI(api_key=key)


FINAL_PLAN_KEYS = {"smart_llm": "code_plan_py", "lamma_p": "code_planpddl_py"}


if __name__ == "__main__":
    from loader import load_all, load_method_raw_result, save_method_raw_result, final_method_path  # noqa: E402

    parser = argparse.ArgumentParser()
    parser.add_argument("--task", required=True)
    parser.add_argument("--method", required=True, choices=["lamma_p", "smart_llm"])
    parser.add_argument("--gpt-version", default="gpt-4o")
    parser.add_argument("--run", type=int, default=1)
    parser.add_argument("--n-robots", type=int, default=4)
    args = parser.parse_args()

    data = load_all()
    task_text = data["tasks"][args.task]["task"]
    result_path = final_method_path(args.task, args.method, n_robots=args.n_robots, run=args.run)
    rec = load_method_raw_result(args.task, args.method, n_robots=args.n_robots, run=args.run)
    if not rec:
        raise SystemExit(f"결과 파일이 없습니다: {result_path}")

    text, steps, m, raw = convert_plan(openai_client(), task_text, rec.get("decomposed_plan_py", ""),
                                       rec.get("allocated_plan_py", ""),
                                       rec.get(FINAL_PLAN_KEYS[args.method], ""), args.gpt_version)
    print(text)
    rec["joint_plan_text"], rec["parsed_steps"], rec["convert_raw_output"] = text, steps, raw
    rec.setdefault("metrics", {}).update(m)
    print(f"\n저장: {save_method_raw_result(args.task, args.method, rec, n_robots=args.n_robots, run=args.run)}")
