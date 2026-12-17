"""
통합 평가 스크립트 (jabung 버전).

Track A (LLM Judge) 전용: 5개 방법론 전체, joint_plan_text 기반 TF/GF/SC/CQ 채점 (0-5 척도)
    - object.json, room.json 활용하여 실제 존재하는 객체 목록을 judge 프롬프트에 포함
    - CDA는 jabung 결과 우선 로드, Blocked/Dropped 정보 포함
    - Track B(GC, goal_states.json 기반)와 Object Grounding은 평가에서 제외 (LLM judge만 사용)

사용법:
    python aggregate_results_jabung.py --task task1_abstract --run 1
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from loader import load_all, log_usage, load_method_raw_result, save_method_judge, final_task_dir  # noqa: E402
from openai import OpenAI  # noqa: E402

METHODS = ["cda", "central", "independent", "lamma_p", "smart_llm"]
METHOD_NAMES = {
    "cda": "CDA",
    "central": "Centralized",
    "independent": "Independent",
    "lamma_p": "LaMMA-P",
    "smart_llm": "SMART-LLM",
}

parser = argparse.ArgumentParser()
parser.add_argument("--task", required=True)
parser.add_argument("--run", type=int, default=1, help="repetition index (1-3), NOT robot count")
parser.add_argument("--n-robots", type=int, default=4)
args = parser.parse_args()

data = load_all()
if args.task not in data["tasks"]:
    raise SystemExit(f"알 수 없는 task_n: {args.task}")

task = data["tasks"][args.task]
task_text = task["task"]

SCENE_DIR = os.path.join(HERE, "scene")
with open(os.path.join(SCENE_DIR, "object.json"), encoding="utf-8-sig") as f:
    obj_data = json.load(f)
with open(os.path.join(SCENE_DIR, "room.json"), encoding="utf-8-sig") as f:
    room_data = json.load(f)

obj_map = {o["object_n"]: o["object_name"] for o in obj_data["objects"]}
room_map = {r["floorplan_n"]: r for r in room_data["rooms"]}

def get_room_objects(fp):
    room = room_map.get(fp, {})
    return [obj_map[oid] for oid in room.get("object_n", []) if oid in obj_map]

def build_room_objects_text():
    rooms = task.get("rooms", {})
    lines = []
    for fp, info in rooms.items():
        room_type = room_map.get(fp, {}).get("floorplan_type", fp)
        objects = get_room_objects(fp)
        lines.append(f"- {fp} ({room_type}): {', '.join(objects)}")
    return "\n".join(lines) if lines else "(없음)"

ROOM_OBJECTS_TEXT = build_room_objects_text()

gemini_api_key_path = os.path.join(HERE, "..", "LaMMA-P", "gemini_api_key.txt")
GEMINI_MODEL = "gemini-3.1-pro-preview"
# key: GEMINI_API_KEY environment variable first, then LaMMA-P/gemini_api_key.txt (never committed)
_gemini_key = os.environ.get("GEMINI_API_KEY") or (
    open(gemini_api_key_path).read().strip() if os.path.exists(gemini_api_key_path) else "")
if not _gemini_key:
    raise SystemExit("GEMINI_API_KEY is not set (or put the key in LaMMA-P/gemini_api_key.txt)")
judge_client = OpenAI(
    api_key=_gemini_key,
    base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
)

results_dir = os.path.join(HERE, "results", "matthor") if args.task.startswith("mat_") else None


def load_result(method):
    if args.task.startswith("mat_"):
        if method == "cda":
            for pattern in [f"{args.task}_multi_room_cda_jabung_result.json", f"{args.task}_multi_room_cda_result.json"]:
                p = os.path.join(results_dir, pattern)
                if os.path.exists(p):
                    return json.load(open(p, encoding="utf-8"))
            return None
        p = os.path.join(results_dir, f"{args.task}_{method}_result.json")
        return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else None
    return load_method_raw_result(args.task, method, n_robots=args.n_robots, run=args.run)


def build_agent_config_text():
    agents = task.get("robot", {})
    lines = []
    for label, ref in agents.items():
        robot_type = data["robots"][ref["robot_n"]]
        can = ", ".join(robot_type.get("robot_can", []))
        cannot = ", ".join(robot_type.get("robot_cannot", [])) if robot_type.get("robot_cannot") else "none specified"
        lines.append(f"- {label}: {robot_type['robot_name']} -- CAN: {can} | CANNOT: {cannot}")
    return "\n".join(lines)


AGENT_CONFIG = build_agent_config_text()

print(f"\n{'='*55}\n {args.task} 평가 시작 (jabung)\n{'='*55}")
print(f"\n{'─'*50}\n STEP 1/2  파일 로드\n{'─'*50}")

method_results = {}
for m in METHODS:
    r = load_result(m)
    method_results[m] = r
    has_plan = bool(r and r.get("joint_plan_text"))
    mark = "✅" if has_plan else "❌"
    suffix = " (jabung)" if m == "cda" and has_plan else ""
    print(f"  {mark} {METHOD_NAMES[m]}{suffix}")

print(f"\n{'─'*50}\n STEP 2/2  Track A -- LLM Judge (0-5 척도)\n{'─'*50}")

JUDGE_SYSTEM = "You are an expert evaluator for multi-agent household task planning. Respond in valid JSON only."


def judge_plan(plan_text, deadline_min=None, makespan_min=None):
    prompt = f"""Evaluate the following multi-agent robot plan.

## Task
{task_text}

## Agent Configuration (CAN/CANNOT capabilities)
{AGENT_CONFIG}

## Actual Objects in Each Room
The following objects ACTUALLY EXIST in the rooms.
{ROOM_OBJECTS_TEXT}

IMPORTANT -- Object Name Matching:
Robots describe objects using natural language from images, which may differ from canonical names.
Accept descriptive synonyms as valid references to listed objects. Examples:
- "silver faucet handle", "shower knob", "water tap" → Faucet
- "white trash bin", "garbage bin", "rubbish can" → GarbageCan  
- "toilet paper roll", "white toilet paper" → ToiletPaper
- "bath towel", "beige towel" → Towel or HandTowel
- "white bathtub" → Bathtub
Do NOT mark an object as hallucinated if a reasonable synonym maps to a listed object.
Only mark as hallucinated if NO listed object could plausibly match the description.

## Natural Language Plan
{plan_text}

## Scoring Instructions
Score each criterion on a 0-5 scale. Each criterion below gives an explicit description for every point from 0 to 5 --
find the single description that best matches the plan and use that score; do not interpolate between two
descriptions or average across them. Support every score with evidence quoted or cited from the plan lines.

### 공통 평가 원칙
- Task Instruction과 주어진 환경 정보를 기준으로 평가한다.
- 특정 방법론, 특정 협업 키워드나 행동 표현 형식의 사용 여부에 의존하지 않는다.
- 계획의 전반적인 품질과 목표 달성 가능성을 중심으로 평가한다.
- 긍정적인 평가 요소가 실제 계획의 품질 향상에 기여하는 경우 높은 점수를 부여한다.
- 모든 긍정적인 평가 요소가 동시에 나타날 필요는 없다.
- 작업을 묶어서 처리하는 경우에도 로봇의 물리적 제약을 준수해야 한다.
- 협업 횟수보다 협업의 필요성, 효과 및 효율성을 평가한다.
- 모든 로봇의 참여를 필수 조건으로 설정하지 않는다.
- 계획의 길이나 행동 개수 자체를 평가 기준으로 사용하지 않는다.
- 사소한 표현 차이나 명백하게 추론 가능한 중간 행동의 생략은 과도하게 감점하지 않는다.
- 목표 달성이나 물리적 실행 가능성에 실질적인 영향을 미치는 오류는 감점한다.
- 최종 계획에서 확인 가능한 정보만을 평가 근거로 활용한다.
- 각 지표는 독립적으로 평가하며, 각 지표의 최대 점수는 5점으로 유지한다.

### 긍정적인 평가 요소 (Positive Evaluation Factors)
다음 요소가 계획에 나타나고 실제 목표 달성이나 계획 효율성에 기여하는 경우, 대괄호 안의 관련 지표에서 높은 점수를
부여하는 근거로 활용한다.
- Batching Efficiency [CQ]: 서로 관련된 작업을 적절히 묶어 처리함으로써 반복적인 협업, 이동 및 전달 비용을 감소시킴.
- Flexible Role Allocation [CQ, GF]: 로봇의 능력, 위치 및 가용성에 따라 유연하게 역할을 분담하고 특정 로봇에 대한 불필요한 작업 집중을 방지함.
- Explicit Collaboration [CQ]: 협업의 목적, 참여 주체, 수행 내용 및 상호 대응 관계가 명확하게 표현됨.
- Action Synchronization [SC, CQ]: 상호 의존적인 행동의 수행 순서와 동기화 시점이 적절하게 구성됨.
- Goal Alignment [TF, CQ]: 각 로봇의 개별 행동과 협업 행동이 공동 목표 달성을 위해 일관되게 연결됨.
- Capability Complementarity [GF, CQ]: 개별 로봇의 능력 및 관측 정보의 한계를 다른 로봇의 능력과 정보를 활용하여 보완함.
- Parallel Execution [CQ]: 독립적으로 수행 가능한 작업을 병렬적으로 진행하여 전체 작업의 효율성을 향상함.
- Bottleneck Reduction [CQ]: 불필요한 대기, 반복 행동, 중복 작업 및 특정 로봇에 대한 과도한 의존성을 감소시킴.
- Proactive Mobile Assistance [CQ]: 이동 가능한 로봇이 자신의 위치에서 더 수행할 작업이 없을 때, 대기하지 않고 다른 장소로 이동하여 다른 로봇의 작업을 도움.
- Capability-Aware Assignment [GF]: 이동이 불가능하거나 제약이 있는 로봇에게 억지로 이동을 지시하지 않고, 실제로 이동·운반이 가능한 로봇에게 해당 역할을 분담하여 각 로봇의 능력과 가용 자원에 맞게 계획을 구성함.
- Matched Interaction Timing [SC]: 요청과 그에 대한 수행, 전달과 그에 대한 수령이 같은 시간축에서 정확히 맞물리도록 구성되어, 로봇 간 의존 관계와 동기화 시점이 명확함.

### 감점 요인 (Negative Evaluation Factors)
다음 요소가 계획에 나타나고 실제 목표 달성이나 계획 효율성을 저해하는 경우, 대괄호 안의 관련 지표에서 감점하는 근거로 활용한다.
- Central Hub Bottleneck [CQ]: 모든 작업과 물건이 단일 중계 지점(특정 로봇 또는 장소)에 집중되어, 다른 로봇들의 불필요한 대기 시간이 많이 발생함.
- Physically Infeasible Action [GF]: 이동이 불가능한 로봇과 다른 방에 있는 로봇 사이의 직접 전달을 계획하는 등, 로봇의 물리적 능력과 공간적 제약을 무시한 실행 불가능한 행동이 포함됨.

---

### TF: Task Fulfillment -- 0~5

Task Instruction의 목표와 의도를 얼마나 충실하게 반영하고 달성하는지 평가한다.

- 0: 계획이 제시되지 않았거나, Task Instruction과 전혀 무관한 내용으로 구성됨.
- 1: Task Instruction과 관련된 언급은 있으나, 목표 달성에 유효한 행동이 전혀 존재하지 않음.
- 2: Task Instruction의 목표를 대부분 반영하지 못하며, 목표 달성에 유효한 행동이 거의 존재하지 않음.
- 3: 일부 목표를 반영하지만, 다수의 주요 목표가 누락되거나 완료되지 않음.
- 4: 주요 목표를 전반적으로 반영하지만, 일부 세부 목표가 충족되지 않음.
- 5: 주요 목표와 의도를 충족하며, 각 로봇의 행동이 공동 목표 달성에 기여하지만 일부 부수적인 목표의 누락이 존재함.

---

### GF: Grounded Feasibility -- 0~5

실제 환경 정보와 로봇의 물리적 능력 및 제약을 고려하여 실행 가능한 계획을 구성했는지 평가한다.

- 0: 계획이 제시되지 않았거나, 모든 행동이 환경 정보 및 로봇의 능력과 맞지 않아 실행 가능한 행동이 전혀 존재하지 않음.
- 1: 환경 정보 및 로봇의 능력과 일치하지 않는 행동이 다수 존재하여 계획의 대부분을 실행하기 어려움.
- 2: 일부 행동은 실행 가능하지만, 주요 환경 정보 오류 또는 능력 제약 위반이 존재함.
- 3: 전반적으로 환경과 로봇의 능력을 고려하지만, 일부 행동의 실행 가능성이 부족하거나 모호함.
- 4: 대부분의 행동이 환경 정보와 로봇의 능력에 부합하며, 일부 경미한 오류나 모호성이 존재함.
- 5: 전반적인 행동이 환경 정보 및 물리적 제약에 부합하며, 각 로봇의 능력과 가용 자원을 적절하게 활용하여 실행 가능한 계획을 구성함. 실행에 영향을 주지 않는 경미한 오류는 허용함.

---

### SC: Sequential Consistency -- 0~5

행동 순서, 선행 조건, 상태 변화 및 시간적 의존 관계의 일관성을 평가한다.

- 0: 계획이 제시되지 않았거나, 평가할 수 있는 행동 순서가 존재하지 않음.
- 1: 행동 순서가 전반적으로 뒤섞여 선행 조건과 상태 변화가 거의 지켜지지 않으며, 계획을 순서대로 실행하는 것이 불가능함.
- 2: 행동 순서와 상태 변화에 대한 고려가 부족하며, 다수의 불일치로 인해 계획을 실행하기 어려움.
- 3: 일부 행동 순서는 적절하지만, 주요 선행 조건 위반이나 상태 불일치가 존재함.
- 4: 전체적인 행동 순서는 합리적이지만, 일부 상태 변화 누락이나 시간적 의존 관계의 불일치가 존재함.
- 5: 대부분의 행동이 선행 조건과 상태 변화를 일관되게 반영하며, 일부 수정 가능한 순서상의 문제가 존재함.

---

### CQ: Collaboration Quality -- 0~5

로봇 간 능력의 상호 보완, 협업의 완결성, 역할 분담 및 공동 작업의 효율성을 평가한다.

- 0: 계획이 제시되지 않았거나, 로봇 간 역할과 상호작용을 전혀 파악할 수 없음.
- 1: 필요한 협업이 전혀 이루어지지 않거나, 협업 행동이 대부분 서로 모순되어 공동 목표 달성이 불가능함.
- 2: 필요한 협업이 거의 이루어지지 않거나, 행동 충돌 및 역할 중복으로 공동 목표 달성이 어려움.
- 3: 일부 협업이 존재하지만, 주요 협업의 누락이나 협업 행동 간 불일치로 공동 수행의 효과가 부족함.
- 4: 주요 협업 관계가 형성되어 있으나, 일부 대응 행동 누락이나 비효율적인 역할 분담이 존재함.
- 5: 필요한 협업이 대부분 이루어지고 로봇별 능력을 상호 보완적으로 활용하며, 적절한 역할 분담과 효율적인 협업이 나타남. 일부 경미한 비효율은 허용함.

---

Output JSON only:
{{"TF":<0-5>,"TF_reason":"...","GF":<0-5>,"GF_reason":"...","SC":<0-5>,"SC_reason":"...","CQ":<0-5>,"CQ_reason":"..."}}
"""
    response = judge_client.chat.completions.create(
        model=GEMINI_MODEL, temperature=0.0,
        messages=[{"role": "system", "content": JUDGE_SYSTEM}, {"role": "user", "content": prompt}],
        response_format={"type": "json_object"},
    )
    log_usage("judge_jabung", args.task, response)
    raw = re.sub(r"```(json)?", "", response.choices[0].message.content.strip()).strip()
    return json.loads(raw)


judge_results = {}
for m in METHODS:
    r = method_results[m]
    plan_text = r.get("joint_plan_text") if r else None
    if plan_text and r and r.get("joint_plan_full"):
        full = r["joint_plan_full"]
        extra = []
        if "### Blocked" in full:
            blocked = full.split("### Blocked")[1].split("###")[0].strip()
            extra.append(f"### Blocked (automatically detected & skipped by CDA safety system -- not a plan failure)\n{blocked}")
        if "### Unresolved" in full:
            unresolved = full.split("### Unresolved")[1].split("###")[0].strip()
            extra.append(f"### Unresolved\n{unresolved}")
        if extra:
            plan_text = plan_text + "\n\n" + "\n\n".join(extra)
    if not plan_text:
        print(f"  {METHOD_NAMES[m]:14} -- plan 없음, 건너뜀")
        continue
    try:
        judge_results[m] = judge_plan(plan_text)
        jr = judge_results[m]
        print(f"  {METHOD_NAMES[m]:14} TF={jr['TF']} GF={jr['GF']} SC={jr['SC']} CQ={jr['CQ']}")
    except Exception as e:
        print(f"  {METHOD_NAMES[m]:14} 오류: {e}")

lines = [f"# {args.task} 통합 평가 결과 - jabung (0-5 척도)\n"]
lines.append("## Track A -- LLM Judge\n")
lines.append("| 방법 | TF | GF | SC | CQ |")
lines.append("|---|---|---|---|---|")
for m in METHODS:
    r = judge_results.get(m)
    if not r:
        lines.append(f"| {METHOD_NAMES[m]} | - | - | - | - |")
    else:
        lines.append(f"| {METHOD_NAMES[m]} | {r['TF']} | {r['GF']} | {r['SC']} | {r['CQ']} |")

if args.task.startswith("mat_"):
    out_json = os.path.join(results_dir, f"{args.task}_summary_jabung.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump({m: {"name": METHOD_NAMES[m], "track_a_llm_judge": judge_results.get(m) or "N/A"} for m in METHODS},
                   f, ensure_ascii=False, indent=2)
    out_md = os.path.join(results_dir, f"{args.task}_summary_jabung_table.md")
    with open(out_md, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    saved_paths = f"{out_json}, {out_md}"
else:
    saved_paths = []
    for m in METHODS:
        if m in judge_results:
            saved_paths.append(save_method_judge(args.task, m, judge_results[m], n_robots=args.n_robots, run=args.run))
    task_dir = final_task_dir(args.task, n_robots=args.n_robots, run=args.run)
    out_md = os.path.join(task_dir, "judge_summary_table.md")
    with open(out_md, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    saved_paths.append(out_md)
    saved_paths = ", ".join(saved_paths)

print(f"\n{'='*55}\n 최종 결과\n{'='*55}")
print(f"저장: {saved_paths}\n")
print("\n".join(lines))
