"""
LaMMA-P / SMART-LLM의 최종 계획을 공통 Joint Plan 형식([t=...], 태그)으로 바꾼다.

원칙: 형식만 바꾼다. 행동을 더하거나 빼거나 합치지 않는다.
  1) 코드가 최종 계획에서 행동을 뽑아 번호를 붙인다.
       SMART-LLM : 최종 코드(code_plan_py)의 함수별 skill 호출
       LaMMA-P   : 최종 PDDL 계획(code_planpddl_py)의 "<시간>: (start (Action Robot args))" 줄
  2) 코드가 t를 매긴다.
       SMART-LLM : 스레드를 같이 start하면 병렬, join 뒤에 start한 함수는 그 뒤. 함수 안의 k번째 행동은
                   시작 칸 + k. 함수를 직접 부르면 순서대로.
       LaMMA-P   : 시작 시간(정수 부분) 순서. 한 로봇은 한 t에 하나만.
  3) LLM 호출 1번 (temperature 0): 번호마다 영어 한 문장. SMART-LLM은 같은 호출에서 함수 -> 로봇도 답한다
     (최종 코드에 로봇이 적혀 있지 않아서, 배정 문장과 코드 주석을 보고 정한다).
     분해 결과는 넣지 않는다 (이전 버전은 분해 결과의 행동으로 빈 곳을 채웠다).
  4) 코드가 점검한다: 번호가 모두 정확히 한 번씩 있는지, 로봇이 모두 정해졌는지. 틀리면 다시 묻고(최대 3번),
     그래도 빠진 문장은 행동 원문을 그대로 쓴다. 행동은 절대 버리지 않는다.
태그는 붙이지 않는다 (태그는 CDA에만 있다). 협업(SMART-LLM의 팀, 다른 로봇을 향한 행동)은 문장으로 드러난다.
변환 비용은 방법 자체의 비용과 섞지 않고 metrics["convert_*"]에 따로 기록한다.

다시 변환만 하고 싶을 때 (계획 생성은 다시 하지 않음):
    python convert_to_joint_plan.py --task task1_abstract --method smart_llm --n-robots 4 --run 1
"""
import argparse
import ast
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from joint_plan_format import render  # noqa: E402

MAX_TRIES = 3
_NOT_ACTIONS = {"Thread", "sleep", "print", "start", "join", "len", "range", "str", "int", "list", "dict", "set"}


# ------------------------------------------------------------------------------------------------
# 1) 행동 뽑기
# ------------------------------------------------------------------------------------------------
def _code_blocks(text: str) -> str:
    blocks = re.findall(r"```(?:python|py)?\s*\n(.*?)```", text or "", re.S)
    return "\n\n".join(blocks) if blocks else (text or "")


def _call_name(node: ast.Call):
    f = node.func
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute):
        return f.attr
    return None


def _arg_text(a) -> str:
    if isinstance(a, ast.Constant):
        return str(a.value)
    try:
        return ast.unparse(a)
    except Exception:  # noqa: BLE001
        return "?"


def _calls_in_order(nodes) -> list:
    """문장 순서대로 Call 노드 (중첩된 for/if/with 안도 포함)."""
    out = []
    for n in nodes:
        for c in ast.walk(n):
            if isinstance(c, ast.Call):
                out.append(c)
    return sorted(out, key=lambda c: (c.lineno, c.col_offset))


def extract_smart(code_text: str):
    """반환: (functions, order, issues)
    functions: {함수 이름: [{"action", "args", "raw", "comment"}...]}
    order    : [(함수 이름, 시작 칸)]  (스레드/직접 호출 순서로 정한 시작 칸)"""
    code = _code_blocks(code_text)
    issues = []
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        # 원문에 설명 문장이 섞여 있으면 def/호출 줄만 남겨 다시 시도
        kept = [ln for ln in code.splitlines() if re.match(r"^(\s+|def |import |from |[A-Za-z_]\w*\s*[=.(])", ln)]
        try:
            tree = ast.parse("\n".join(kept))
            issues.append(f"code had non-Python lines, parsed the code lines only ({e.msg})")
        except SyntaxError as e2:
            if not re.search(r"^\s*def \w+\s*\(", code, re.M):
                return {}, [], ["the final output has no code (no function definitions)"]
            return {}, [], [f"could not parse the final code: {e2.msg}"]

    defs = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    lines = code.splitlines()

    def actions_of(fname, seen=()):
        acts = []
        for c in _calls_in_order(defs[fname].body):
            name = _call_name(c)
            if not name or name in _NOT_ACTIONS:
                continue
            if name in defs:                      # 함수가 다른 함수를 부르면 그 행동을 그 자리에 넣는다
                if name not in seen:
                    acts += actions_of(name, seen + (fname,))
                continue
            if not name[:1].isupper():            # skill은 대문자로 시작 (GoToObject, InspectObject ...)
                continue
            args = [_arg_text(a) for a in c.args]
            raw = f"{name}({', '.join(repr(a) for a in args)})"
            acts.append({"action": name, "args": args, "raw": raw})
        return acts

    functions = {f: actions_of(f) for f in defs}
    comments = {f: " ".join(ln.strip() for ln in lines[defs[f].lineno - 1:defs[f].end_lineno]
                            if ln.strip().startswith("#")) for f in defs}

    # 실행 순서: 모듈 수준 문장을 차례로 읽는다
    thread_target, started, order, base = {}, {}, [], 0
    for st in tree.body:
        for c in _calls_in_order([st]):
            name = _call_name(c)
            if name == "Thread":
                tgt = next((k.value.id for k in c.keywords if k.arg == "target" and isinstance(k.value, ast.Name)), None)
                var = st.targets[0].id if isinstance(st, ast.Assign) and isinstance(st.targets[0], ast.Name) else None
                if tgt in defs and var:
                    thread_target[var] = tgt
            elif name in ("start", "join") and isinstance(c.func, ast.Attribute) and isinstance(c.func.value, ast.Name):
                f = thread_target.get(c.func.value.id)
                if not f:
                    continue
                if name == "start" and f not in started:
                    started[f] = base
                    order.append((f, base))
                elif name == "join" and f in started:
                    base = max(base, started[f] + len(functions[f]))
            elif name in defs and isinstance(st, ast.Expr):   # 함수를 직접 부름 -> 순서대로
                order.append((name, base))
                base += len(functions[name])
    invoked = {f for f, _ in order}
    if not order:                                 # 실행 부분이 없으면 모든 함수를 같이 시작한 것으로
        order = [(f, 0) for f in defs]
        if defs:
            issues.append("the code never starts its functions; all functions are taken as starting together")
    else:
        for f in defs:
            if f not in invoked and functions[f]:
                issues.append(f"function {f} is defined but never run by the code; its actions are left out")
    order = [(f, s) for f, s in order if functions.get(f)]
    for f, _ in order:
        for a in functions[f]:
            a["comment"] = comments[f]
    return functions, order, issues


# 시간 뒤의 ":"는 없어도 된다: "(0.0 (goto robot1 desk))" 형식 (mat_vague_7, run10)
_PDDL_LINE = re.compile(r"^\s*\(?\s*(\d+(?:\.\d+)?)\s*:?\s*\(\s*(?:(start|end)\s+)?\(?\s*([A-Za-z_][\w-]*)([^()]*)\)", re.I)


def extract_lamma(plan_text: str):
    """반환: (actions, issues). actions: [{"time", "action", "args", "robot", "raw"}] (시간 순)"""
    acts, issues = [], []
    for ln in (plan_text or "").splitlines():
        m = _PDDL_LINE.match(ln)
        if not m:
            continue
        time_, kind, name, rest = float(m.group(1)), (m.group(2) or "").lower(), m.group(3), m.group(4)
        if kind == "end":
            continue
        args = rest.split()
        robot = None
        for a in args:
            mr = re.search(r"robot\s*_?(\d+)", a, re.I)
            if mr:
                robot = f"R{int(mr.group(1))}"
                break
        if robot is None:
            issues.append(f"no robot in PDDL line, left out: {ln.strip()}")
            continue
        acts.append({"time": time_, "action": name, "args": args, "robot": robot,
                     "raw": f"({name} {' '.join(args)})".replace(" )", ")")})
    if not acts:
        # 다른 형식: "<시간>: (:durative-action Name\n  :parameters (robot2 living_room) ..." (task4, run1)
        for m in re.finditer(r"(\d+(?:\.\d+)?)\s*:\s*\(\s*:durative-action\s+([A-Za-z_][\w-]*)(.*?):parameters\s*\(([^)]*)\)",
                             plan_text or "", re.S | re.I):
            args = m.group(4).split()
            mr = next((re.search(r"robot\s*_?(\d+)", a, re.I) for a in args if re.search(r"robot\s*_?(\d+)", a, re.I)), None)
            if not mr:
                issues.append(f"no robot in durative action {m.group(2)}, left out")
                continue
            acts.append({"time": float(m.group(1)), "action": m.group(2), "args": args,
                         "robot": f"R{int(mr.group(1))}", "raw": f"({m.group(2)} {' '.join(args)})"})
        if acts:
            issues.append("final plan lists timed durative-action definitions instead of plan lines; read those")
    if not acts:
        issues.append("no timed PDDL action lines found in the final plan")
    acts.sort(key=lambda a: a["time"])           # 같은 시간은 원래 순서 유지 (stable)
    return acts, issues


# ------------------------------------------------------------------------------------------------
# 2) t 매기기
# ------------------------------------------------------------------------------------------------
def schedule(items):
    """items: [{"robot", "want"}] (한 로봇의 행동은 이미 순서대로). 한 로봇은 한 t에 하나.
    t = max(원하는 칸, 그 로봇의 다음 빈 칸)."""
    free = {}
    for it in items:
        t = max(it["want"], free.get(it["robot"], 0))
        it["t"] = t
        free[it["robot"]] = t + 1
    return items


# ------------------------------------------------------------------------------------------------
# 3) LLM: 번호마다 한 문장 (+ SMART-LLM은 함수 -> 로봇)
# ------------------------------------------------------------------------------------------------
WORD_PROMPT = """You turn the actions of a robot plan into plain English. You only reword: every numbered action
becomes exactly one short English sentence that says that action with its own objects and nothing else.
Do not add, drop, merge or split actions, and do not add objects, places or purposes that the action does not name.
If an action name is unusual (for example ClearSpace or InspectObject), say it plainly in words.
Write a sentence for the robot doing it, without naming the robot (for example "Pick up the bread.").
If an action is aimed at another robot (for example PutObject('Bread', 'Robot2')), it gives the object to that
robot: say so and write that robot as R<n> (for example "Give the bread to R2.").
{robot_part}
## Actions
{actions}

Answer with JSON only:
{answer_shape}"""

ROBOT_PART = """
## Which robot runs each function
The final code below does not name its robots. Decide which robot runs each function from the planner's own
allocation text and the comments in the code. Use only robots the planner itself chose. If the planner gave a
function to a team, list every robot of that team, and for each action of that function say which team member
does it ("action_robots", by action number): follow the planner's allocation text; where it does not say, pick the
team member whose room and mobility fit the action. An action aimed at another robot (for example
PutObject('Bread', 'Robot2')) is done by the robot that hands the object over, not by the robot it is aimed at.
Give "action_robots" for every action of every team function; leave it empty when there is no team.
Robots: {robots}

### Planner's allocation text
{allocated}

### Functions in the final code (with their comments)
{functions}
"""


def _ask(client, model, prompt):
    t0 = time.time()
    r = client.chat.completions.create(model=model, temperature=0.0, response_format={"type": "json_object"},
                                       messages=[{"role": "user", "content": prompt}])
    u = getattr(r, "usage", None)
    m = {"sec": time.time() - t0, "in": u.prompt_tokens if u else 0, "out": u.completion_tokens if u else 0}
    try:
        return json.loads(r.choices[0].message.content or "{}"), m, r.choices[0].message.content
    except json.JSONDecodeError:
        return {}, m, r.choices[0].message.content


def word_actions(client, model, numbered, need_robots=None, allocated="", robots=None, func_info="",
                 id_func=None):
    """numbered: {id: raw action text}. 반환: (sentences, func_robots, metrics, raw_outputs, issues)"""
    robot_part = ""
    shape = '{"sentences": {"1": "<sentence>", "2": "<sentence>", ...}}'
    if need_robots:
        robot_part = ROBOT_PART.format(
            robots="; ".join(f"{r['name']} ({r['room']}, {'mobile' if r['mobile'] else 'fixed'})" for r in robots),
            allocated=(allocated or "(none)").strip(), functions=func_info)
        shape = ('{"robots": {"<function name>": ["robot1", ...], ...},\n'
                 ' "action_robots": {"<action number in a team function>": "robot2", ...},\n'
                 ' "sentences": {"1": "<sentence>", "2": "<sentence>", ...}}')
    acts = "\n".join(f"{i}. {txt}" for i, txt in numbered.items())
    prompt = WORD_PROMPT.format(robot_part=robot_part, actions=acts, answer_shape=shape)

    sentences, func_robots, action_robots, raws, issues = {}, {}, {}, [], []
    met = {"convert_wall_time_sec": 0.0, "convert_prompt_tokens": 0, "convert_completion_tokens": 0,
           "convert_llm_calls": 0}
    valid_robots = {r["name"].lower() for r in robots or []}
    for attempt in range(MAX_TRIES):
        ans, m, raw = _ask(client, model, prompt)
        raws.append(raw)
        met["convert_wall_time_sec"] += m["sec"]
        met["convert_prompt_tokens"] += m["in"]
        met["convert_completion_tokens"] += m["out"]
        met["convert_llm_calls"] += 1
        got = {str(k): str(v).strip() for k, v in (ans.get("sentences") or {}).items() if str(v).strip()}
        for k in numbered:                        # 이번 답에서 맞는 것만 채운다 (이전 답에서 받은 건 유지)
            if str(k) in got and str(k) not in sentences:
                sentences[str(k)] = got[str(k)]
        extra = set(got) - {str(k) for k in numbered}
        if need_robots:
            for f, rs in (ans.get("robots") or {}).items():
                rs = [str(x).lower().replace(" ", "") for x in (rs if isinstance(rs, list) else [rs])]
                rs = [x for x in rs if x in valid_robots]
                if f in need_robots and rs and f not in func_robots:
                    func_robots[f] = rs
            for k, v in (ans.get("action_robots") or {}).items():
                v = str(v).lower().replace(" ", "")
                if v in valid_robots and str(k) not in action_robots:
                    action_robots[str(k)] = v
        missing = [k for k in numbered if str(k) not in sentences]
        no_robot = [f for f in (need_robots or []) if f not in func_robots]
        teams = {f for f, rs in func_robots.items() if len(rs) > 1}
        no_member = [k for k, f in (id_func or {}).items() if f in teams
                     and action_robots.get(str(k)) not in func_robots[f]]
        if not missing and not no_robot and not extra and not no_member:
            break
        for k in no_member:                       # 팀 밖 답은 버리고 다시 묻는다
            action_robots.pop(str(k), None)
        prompt += (f"\n\nYour previous answer had problems: missing sentences for {missing or 'none'}, "
                   f"unknown numbers {sorted(extra) or 'none'}, functions without a robot {no_robot or 'none'}, "
                   f"team actions without a team member {no_member or 'none'}. Answer again with the whole JSON.")
    for k in numbered:
        if str(k) not in sentences:
            sentences[str(k)] = numbered[k]
            issues.append(f"action {k}: no sentence after {MAX_TRIES} tries, the action text is used as is")
    return sentences, func_robots, met, raws, issues, action_robots


# ------------------------------------------------------------------------------------------------
# 전체
# ------------------------------------------------------------------------------------------------
def _rid(name: str) -> str:
    """"robot2" / "Robot 2" -> "R2"."""
    return "R" + str(int(re.search(r"(\d+)", name).group(1)))


def _robot_skills(robots):
    return {_rid(r['name']): set(r.get("skills") or []) for r in robots or []}


def convert_plan(client, task_text: str, decomposed: str, allocated: str, final_plan: str,
                 model: str = "gpt-4o", method: str = None, robots: list = None):
    """반환: (공통 형식 텍스트, step 목록, metrics, raw). raw는 변환 과정 기록(dict)이다.
    decomposed/task_text는 받지만 LLM에 넣지 않는다 (호출하는 쪽과의 호환용)."""
    if method not in ("smart_llm", "lamma_p"):
        raise ValueError("method must be smart_llm or lamma_p")
    record = {"convert_version": 2, "method": method, "issues": []}

    if method == "lamma_p":
        acts, issues = extract_lamma(final_plan)
        record["issues"] += issues
        floors = sorted({int(a["time"]) for a in acts})
        rank = {f: i for i, f in enumerate(floors)}
        items = [{"id": i + 1, "robot": a["robot"], "want": rank[int(a["time"])], "raw": a["raw"]}
                 for i, a in enumerate(acts)]
        numbered = {it["id"]: it["raw"] for it in items}
        sentences, _, met, raws, issues, _ = (word_actions(client, model, numbered) if numbered
                                              else ({}, {}, {}, [], [], {}))
    else:
        functions, order, issues = extract_smart(final_plan)
        record["issues"] += issues
        flat, i = [], 0
        for f, start in order:
            for k, a in enumerate(functions[f]):
                i += 1
                flat.append({"id": i, "func": f, "want": start + k, "raw": a["raw"], "action": a["action"]})
        numbered = {it["id"]: it["raw"] for it in flat}
        func_info = "\n".join(f"- {f}: {functions[f][0].get('comment') or '(no comments)'} | actions: "
                              + ", ".join(a['raw'] for a in functions[f]) for f, _ in order)
        need = [f for f, _ in order]
        if numbered:
            sentences, func_robots, met, raws, issues, action_robots = word_actions(
                client, model, numbered, need, allocated, robots, func_info,
                id_func={it["id"]: it["func"] for it in flat})
        else:
            sentences, func_robots, met, raws, issues, action_robots = {}, {}, {}, [], [], {}
        for it in flat:                           # an action aimed at another robot = giving it the object
            args = next((a["args"] for a in functions[it["func"]] if a["raw"] == it["raw"]), [])
            tgt = next((a for a in args if re.fullmatch(r"\s*robot\s*_?\d+\s*", str(a), re.I)), None)
            objs = [a for a in args if a is not tgt]
            if tgt and objs:
                obj = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(objs[0])).lower()
                sentences[str(it["id"])] = f"Give the {obj} to {_rid(tgt)}."
        record["function_robots"] = func_robots
        record["team_action_robots"] = action_robots
        skills = _robot_skills(robots)
        mobile = {_rid(r['name']): bool(r.get("mobile")) for r in robots or []}
        items = []
        for it in flat:
            team = [_rid(r) for r in func_robots.get(it["func"], [])]
            if not team:
                # 마지막 수단: 함수 주석에 로봇이 하나만 적혀 있으면 그 로봇
                cm = set(re.findall(r"[Rr]obot\s*(\d+)", functions[it["func"]][0].get("comment", "")))
                team = [f"R{int(x)}" for x in sorted(cm)] if len(cm) == 1 else []
            if not team:
                record["issues"].append(f"action {it['id']} ({it['raw']}): no robot for function {it['func']}, left out")
                continue
            # 팀이면 LLM이 행동별로 고른 팀원. 답이 없거나 팀 밖이면 그 skill을 가진 첫 팀원, 그것도 없으면 첫 팀원
            pick = action_robots.get(str(it["id"]))
            pick = _rid(pick) if pick else None
            if len(team) > 1 and pick not in team:
                record["issues"].append(f"action {it['id']}: no team member chosen, took the first one with the skill")
                pick = None
            if not pick:                          # 예비: skill이 있는 팀원 중 이동 가능한 로봇 먼저
                able = [r for r in team if it["action"] in skills.get(r, set())] or team
                pick = next((r for r in able if mobile.get(r)), able[0])
            it["robot"] = pick
            if len(team) > 1:                     # the planner gave this subtask to a team: say so
                it["team"] = [r for r in team if r != pick]
            items.append(it)
    record["issues"] += issues
    record["actions"] = [{"id": it["id"], "raw": it["raw"], **({"func": it["func"]} if "func" in it else {})}
                         for it in (items if method == "lamma_p" else flat)]
    record["llm_outputs"] = raws

    schedule(items)
    def with_team(it, text):
        """SMART-LLM team subtask: the sentence names the other team members (from the planner's own
        allocation). Only words are added, no action."""
        others = [r for r in it.get("team", []) if not re.search(rf"\b{r}\b", text)]
        if not others:
            return text
        return text.rstrip(".") + f" (together with {' and '.join(others)})."
    steps = [{"t": it["t"], "robot": it["robot"], "tag": None,
              "text": with_team(it, sentences.get(str(it["id"]), it["raw"])), "source": it["raw"]} for it in items]
    text = render(steps) if steps else "### Joint Plan"
    record["n_actions"], record["n_steps"] = len(numbered), len(steps)
    metrics = {"convert_wall_time_sec": 0.0, "convert_prompt_tokens": 0, "convert_completion_tokens": 0,
               "convert_llm_calls": 0}
    metrics.update(met or {})
    return text, steps, metrics, record


def openai_client():
    from openai import OpenAI
    key = os.environ.get("OPENAI_API_KEY") or open(os.path.join(HERE, "..", "LaMMA-P", "api_key.txt")).read().strip()
    return OpenAI(api_key=key)


FINAL_PLAN_KEYS = {"smart_llm": "code_plan_py", "lamma_p": "code_planpddl_py"}


def robots_of(rec: dict, task: str | None = None, data: dict | None = None, n_robots: int = 4) -> list:
    """저장된 결과의 입력 파일에서 로봇 목록 (name, room, mobile, skills).
    입력 파일이 다른 컴퓨터 경로라 없으면, 같은 입력을 다시 만든다 (external_inputs, 같은 내용)."""
    try:
        with open(rec["input_file"], encoding="utf-8") as f:
            return json.load(f)["robots"]
    except (OSError, KeyError, ValueError):
        if task and data:
            from external_inputs import build_external_input
            return build_external_input(task, data, n_robots)["robots"]
        return []


if __name__ == "__main__":
    from loader import load_all, load_method_raw_result, save_method_raw_result, final_method_path  # noqa: E402

    parser = argparse.ArgumentParser()
    parser.add_argument("--task", required=True)
    parser.add_argument("--method", required=True, choices=["lamma_p", "smart_llm"])
    parser.add_argument("--gpt-version", default="gpt-4o")
    parser.add_argument("--run", type=int, default=1)
    parser.add_argument("--n-robots", type=int, default=4)
    parser.add_argument("--no-save", action="store_true", help="결과 파일에 저장하지 않고 출력만")
    args = parser.parse_args()

    data = load_all()
    task_text = data["tasks"][args.task]["task"]
    result_path = final_method_path(args.task, args.method, n_robots=args.n_robots, run=args.run)
    rec = load_method_raw_result(args.task, args.method, n_robots=args.n_robots, run=args.run)
    if not rec:
        raise SystemExit(f"결과 파일이 없습니다: {result_path}")

    text, steps, m, raw = convert_plan(openai_client(), task_text, rec.get("decomposed_plan_py", ""),
                                       rec.get("allocated_plan_py", ""), rec.get(FINAL_PLAN_KEYS[args.method], ""),
                                       args.gpt_version, method=args.method,
                                       robots=robots_of(rec, args.task, data, args.n_robots))
    print(text)
    print(f"\n행동 {raw['n_actions']}개 -> 단계 {raw['n_steps']}개, 문제: {raw['issues'] or '없음'}")
    if not args.no_save:
        for k in [k for k in rec.get("metrics", {}) if k.startswith("convert_")]:
            del rec["metrics"][k]
        rec["joint_plan_text"], rec["parsed_steps"], rec["convert_raw_output"] = text, steps, raw
        rec.setdefault("metrics", {}).update(m)
        print(f"저장: {save_method_raw_result(args.task, args.method, rec, n_robots=args.n_robots, run=args.run)}")
