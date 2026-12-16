"""
SMART-LLM을 CDA 실험의 공통 입력으로 돌리는 버전 (원본: scripts/run_llm.py).

원본과 같은 것: 3단계 흐름(분해 -> 할당 -> 코드), few-shot 프롬프트 파일, 단계별 문장·system 메시지,
max_tokens, frequency_penalty, 로그 폴더 형식(decomposed_plan.py / allocated_plan.py / code_plan.py).

원본과 다른 것 (입력을 다른 방법과 똑같이 맞추기 위해서만):
- 물체 목록: AI2-THOR에서 main room 하나의 물체 목록을 가져오던 것을 없애고, 다른 방법과 같은
  관측(로봇별 사진 2장 + 안 보이는 물건 목록)을 준다. 사진은 원래 물체 목록이 들어가던 모든 호출에
  첨부한다 (detail "low", CDA와 같은 방식).
- 로봇: resources/robots.py의 robot8/9/29 대신 입력 파일의 로봇(방, 고정 여부, 다른 방법과 같은 능력
  문장, 그 능력에서 옮긴 SMART-LLM skill 이름)을 쓴다.
- temperature: --temperature (기본 0.5, 원본은 0).
- AI2-THOR를 켜지 않는다.

사용법 (SMART-LLM 폴더에서):
    python scripts/run_llm_cda.py --input <입력 json> --gpt-version gpt-4o
입력 json: {"task": str, "robots": [...], "observations": [{"label", "room", "images", "hidden"}]}
"""
import argparse
import base64
import json
import mimetypes
import os
import sys
from datetime import datetime
from pathlib import Path

import openai

sys.path.append(".")
import resources.actions as actions  # noqa: E402

_total_tokens = {"prompt": 0, "completion": 0, "calls": 0}


def LM(messages, gpt_version, max_tokens=128, temperature=0.5, frequency_penalty=0):
    """원본 LM()의 chat 경로와 같다 (temperature만 인자로 받음)."""
    kwargs = dict(model=gpt_version, messages=messages)
    if "gpt-5" in gpt_version:
        kwargs["max_completion_tokens"] = max_tokens
    else:
        kwargs["max_tokens"] = max_tokens
        kwargs["temperature"] = temperature
        kwargs["frequency_penalty"] = frequency_penalty
    response = openai.chat.completions.create(**kwargs)
    _total_tokens["calls"] += 1
    if getattr(response, "usage", None):
        _total_tokens["prompt"] += response.usage.prompt_tokens or 0
        _total_tokens["completion"] += response.usage.completion_tokens or 0
    return response, (response.choices[0].message.content or "").strip()


def image_part(path, detail="low"):
    if not os.path.exists(path):
        return None
    mime = mimetypes.guess_type(os.path.basename(path))[0] or "image/png"
    b64 = base64.b64encode(Path(path).read_bytes()).decode()
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}", "detail": detail}}


def observation_text(observations):
    """원래 `objects = [...]`가 들어가던 자리에 넣는 관측 설명 (사진은 따로 첨부)."""
    hidden = {o["label"]: [h for h in o["hidden"]] for o in observations}
    lines = ["\n\n# OBSERVATIONS",
             "# There is no object list. Each robot's room is shown in the attached images",
             "# (the images are labeled with the robot that sees them).",
             "# Objects that are not visible in the images (for example inside a closed cabinet), per robot:",
             f"hidden_objects = {hidden}"]
    return "\n".join(lines)


def image_blocks(observations):
    blocks = []
    for o in observations:
        parts = [p for p in (image_part(path) for path in o["images"]) if p]
        if parts:
            blocks.append({"type": "text", "text": f"Images from {o['label']} ({o['room']}):"})
            blocks += parts
    return blocks


def user_content(text, images):
    return [{"type": "text", "text": text}] + images


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--gpt-version", type=str, default="gpt-4o")
    parser.add_argument("--temperature", type=float, default=0.5)
    parser.add_argument("--prompt-decompse-set", type=str, default="train_task_decompose")
    parser.add_argument("--prompt-allocation-set", type=str, default="train_task_allocation")
    parser.add_argument("--api-key-file", type=str, default="../LaMMA-P/api_key.txt")
    args = parser.parse_args()

    if not os.environ.get("OPENAI_API_KEY"):
        openai.api_key = Path(args.api_key_file).read_text().strip()

    inp = json.loads(Path(args.input).read_text(encoding="utf-8"))
    task = inp["task"]
    task_robots = inp["robots"]
    observations = inp["observations"]
    objects_ai = observation_text(observations)
    images = image_blocks(observations)
    print(f"\n----Task----\n{task}\nrobots: {len(task_robots)}, images: {sum(1 for b in images if b['type'] == 'image_url')}\n")

    ######## Task Decomposition (원본과 같은 프롬프트 구성) ########
    prompt = "from skills import " + actions.ai2thor_actions
    prompt += "\nimport time"
    prompt += "\nimport threading"
    prompt += objects_ai
    with open(os.getcwd() + "/data/pythonic_plans/" + args.prompt_decompse_set + ".py", "r") as f:
        prompt += "\n\n" + f.read()

    print("Generating Decompsed Plans...")
    curr_prompt = f"{prompt}\n\n# Task Description: {task}"
    messages = [{"role": "user", "content": user_content(curr_prompt, images)}]
    _, decomposed_plan = LM(messages, args.gpt_version, max_tokens=(6000 if "gpt-5" in args.gpt_version else 1300),
                            temperature=args.temperature, frequency_penalty=0.0)

    ######## Task Allocation - SOLUTION ########
    print("Generating Allocation Solution...")
    prompt = "from skills import " + actions.ai2thor_actions
    prompt += "\nimport time"
    prompt += "\nimport threading"
    with open(os.getcwd() + "/data/pythonic_plans/" + args.prompt_allocation_set + "_solution.py", "r") as f:
        prompt += "\n\n" + f.read() + "\n\n"

    no_robot = len(task_robots)
    curr_prompt = prompt + decomposed_plan
    curr_prompt += "\n# TASK ALLOCATION"
    curr_prompt += f"\n# Scenario: There are {no_robot} robots available, The task should be performed using the minimum number of robots necessary. Robots should be assigned to subtasks that match its skills and mass capacity. Using your reasoning come up with a solution to satisfy all contraints."
    curr_prompt += f"\n\nrobots = {task_robots}"
    curr_prompt += f"\n{objects_ai}"
    curr_prompt += "\n\n# IMPORTANT: The AI should ensure that the robots assigned to the tasks have all the necessary skills to perform the tasks. IMPORTANT: Determine whether the subtasks must be performed sequentially or in parallel, or a combination of both and allocate robots based on availablitiy. "
    curr_prompt += "\n# SOLUTION  \n"
    messages = [{"role": "system", "content": "You are a Robot Task Allocation Expert. Determine whether the subtasks must be performed sequentially or in parallel, or a combination of both based on your reasoning. In the case of Task Allocation based on Robot Skills alone - First check if robot teams are required. Then Ensure that robot skills or robot team skills match the required skills for the subtask when allocating. Make sure that condition is met. In the case of Task Allocation based on Mass alone - First check if robot teams are required. Then Ensure that robot mass capacity or robot team combined mass capacity is greater than or equal to the mass for the object when allocating. Make sure that condition is met. In both the Task Task Allocation based on Mass alone and Task Allocation based on Skill alone, if there are multiple options for allocation, pick the best available option by reasoning to the best of your ability."},
                {"role": "system", "content": "You are a Robot Task Allocation Expert"},
                {"role": "user", "content": user_content(curr_prompt, images)}]
    # 원본은 400. gpt-4o는 배정 단계에서 설명과 코드까지 길게 써서 run1의 10개 모두 400에서 잘렸다
    # (2026-12-07). 잘린 배정이 코드 단계에 들어가지 않도록 코드 단계와 같은 1400으로 늘린다.
    _, allocated_plan = LM(messages, args.gpt_version, max_tokens=(6000 if "gpt-5" in args.gpt_version else 1400),
                           temperature=args.temperature, frequency_penalty=0.69)

    ######## Task Allocation - CODE Solution ########
    print("Generating Allocated Code...")
    prompt = "from skills import " + actions.ai2thor_actions
    prompt += "\nimport time"
    prompt += "\nimport threading"
    prompt += objects_ai
    with open(os.getcwd() + "/data/pythonic_plans/" + args.prompt_allocation_set + "_code.py", "r") as f:
        prompt += "\n\n" + f.read() + "\n\n"

    curr_prompt = prompt + decomposed_plan
    curr_prompt += "\n# TASK ALLOCATION"
    curr_prompt += f"\n\nrobots = {task_robots}"
    curr_prompt += allocated_plan
    curr_prompt += "\n# CODE Solution  \n"
    messages = [{"role": "system", "content": "You are a Robot Task Allocation Expert"},
                {"role": "user", "content": user_content(curr_prompt, images)}]
    _, code_plan = LM(messages, args.gpt_version, max_tokens=(6000 if "gpt-5" in args.gpt_version else 1400),
                      temperature=args.temperature, frequency_penalty=0.4)

    ######## 저장 (원본과 같은 로그 형식) ########
    os.makedirs("./logs", exist_ok=True)
    date_time = datetime.now().strftime("%m-%d-%Y-%H-%M-%S-%f")
    folder = os.path.abspath(f"./logs/cda_{inp.get('task_id', 'task')}_{date_time}")
    os.makedirs(folder)
    with open(f"{folder}/log.txt", "w") as f:
        f.write(task)
        f.write(f"\n\nGPT Version: {args.gpt_version}\nTemperature: {args.temperature}")
        f.write(f"\n{objects_ai}")
        f.write(f"\nrobots = {task_robots}")
    for name, text in (("decomposed_plan.py", decomposed_plan), ("allocated_plan.py", allocated_plan),
                       ("code_plan.py", code_plan)):
        with open(f"{folder}/{name}", "w") as f:
            f.write(text)

    print(f"[LOG_FOLDER] {folder}")
    print(f"[TOKEN_USAGE] prompt={_total_tokens['prompt']} completion={_total_tokens['completion']} "
          f"total={_total_tokens['prompt'] + _total_tokens['completion']} calls={_total_tokens['calls']}")
