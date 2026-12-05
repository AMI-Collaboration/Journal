"""Build the CDA-1129 methodology document (HTML -> PDF with headless Edge).
Every table about the examples is filled from ex_task3.json / ex_task1.json, the stage dumps made by
running the current code on recorded (task3) or scripted (task1) LLM answers."""
import html
import json
import os
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
T3 = json.load(open(os.path.join(HERE, "ex_task3.json"), encoding="utf-8"))
T1 = json.load(open(os.path.join(HERE, "ex_task1.json"), encoding="utf-8"))


def e(x):
    return html.escape(str(x))


def table(headers, rows, cls=""):
    h = "".join(f"<th>{x}</th>" for x in headers)
    b = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<table class="{cls}"><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table>'


def pre(text, cls=""):
    return f'<pre class="{cls}">{e(text)}</pre>'


def code(x):
    return f"<code>{e(x)}</code>"


def lst(xs):
    return ", ".join(e(x) for x in xs) if xs else '<span class="muted">—</span>'


def cjson(d):
    """one line per list item, so long LLM outputs stay short"""
    out = ["{"]
    keys = list(d)
    for i, k in enumerate(keys):
        v = d[k]; end = "," if i < len(keys) - 1 else ""
        if isinstance(v, list) and v:
            out.append(f' "{k}": [')
            out += ["   " + json.dumps(x, ensure_ascii=False) + ("," if j < len(v) - 1 else "") for j, x in enumerate(v)]
            out.append(" ]" + end)
        else:
            out.append(f' "{k}": ' + json.dumps(v, ensure_ascii=False) + end)
    return chr(10).join(out + ["}"])


def raw_out(d, key):
    return next((x["output"] for x in d["io"] if x["key"] == key), {})


def plan_rows(d):
    rows = []
    for a, p in d["local_plans"].items():
        for s in p["steps"]:
            extra = []
            if s.get("item"):
                extra.append(f"item={e(s['item'])}")
            if s.get("target"):
                extra.append(f"target={e(s['target'])}")
            if s.get("enables"):
                extra.append(f"enables={e(s['enables'])}")
            if s.get("condition"):
                extra.append(f"condition=“{e(s['condition'])}”")
            if s.get("room") and s["room"] != next(r["room"] for r in d["robots"] if r["id"] == a):
                extra.append(f"room={e(s['room'])}")
            rows.append([f"<b>{e(s['id'])}</b>", e(a), f'<span class="t t-{s["type"]}">{e(s["type"])}</span>',
                         e(s["text"]), "<br>".join(extra) or '<span class="muted">—</span>'])
    return rows


def final_plan(d):
    t = d["joint_plan_text"]
    return t[:t.index("### Provenance")].strip()


def section(t, k):
    t = t[t.index(k):]
    nxt = t.find("\n### ", 4)
    return t if nxt < 0 else t[:nxt]


# ================================================================================================
robots3 = table(
    ["로봇", "방", "몸", "쓸 수 있는 동사 (capability → 동사)", "숨은 물건 (데이터)"],
    [[f"<b>{r['id']}</b>", e(r["room"]), "<span class=nw>이동형</span>" if r["mobile"] else "<b class=nw>고정형</b> (그리퍼)",
      lst(r["verbs"]), e(r["hidden"].replace(chr(10), ", ")) or '<span class="muted">—</span>'] for r in T3["robots"]])

offers3 = table(
    ["로봇", "can_do / can_help", "need_from_others", "has_items", "see_items", "room_state"],
    [[f"<b>{a}</b>", lst(o["can_do"]) + ("<br><i>help:</i> " + lst(o["can_help"]) if o["can_help"] else ""),
      lst(o["need_from_others"]), lst(o["has_items"]), lst(o["see_items"]), lst(o["room_state"])]
     for a, o in T3["offers"].items()], cls="small")

r1raw = raw_out(T3, "offer:R1")
p3 = T3["proposal"]
ans_rows = []
for a, x in p3["answers"].items():
    for y in (x or {}).get("answers", []):
        st = y.get("step", {})
        added = next((z for z in p3["added_steps"] if z["by"] == a and z["for"] == y["request"]), None)
        node = T3["graph"]["nodes"].get(added["step"]) if added else None
        ans_rows.append([f"<b>{a}</b>", e(y["request"]), e(st.get("type")),
                         (f"{e(added['step'])} · {e(added['type'])}" if added else "거절"),
                         e(st.get("text")), e(y.get("source")), e(added["kappa"]) if added else "",
                         e(node["note"]) if node and node.get("note") else '<span class="muted">—</span>'])
answers3 = table(["답한 로봇", "요청", "LLM이 쓴 유형", "추가된 단계", "문장", "source", "kappa", "코드 메모"],
                 ans_rows, cls="small")

g3 = T3["report"]["graph_llm_output"]
g3_show = {k: g3[k] for k in ("states", "same_work", "choices", "drops", "orders") if k in g3}
drops3 = table(["단계", "로봇", "유형", "문장", "이유 (규칙이 기록한 문장)"],
               [[e(x["step"]), e(x["robot"]), e(x["type"]), e(x["text"]), e(x["why"])] for x in T3["report"]["dropped"]],
               cls="small")
removed3 = table(["단계", "로봇", "유형", "문장", "이유"],
                 [[e(x["step"]), e(x["robot"]), e(x["type"]), e(x["text"]), e(x["why"])] for x in T3["report"]["removed"]],
                 cls="small")
gi = T3["graph_input"]
gi_r1 = gi[gi.index("R1 (kitchen"):gi.index("R2 (living_room")]
gi_sum = gi[gi.index("GRAPH SUMMARY"):]
m3 = T3["metrics"]
METRIC_NOTES = [
    ("n_steps_stage2", "Stage 2가 만든 단계 수"), ("n_answer_steps", "Stage 3에서 추가된 답 단계 수"),
    ("n_candidates", "후보 엣지 수"), ("n_requests_no_proposal", "아무도 답하지 않은 요청"),
    ("n_links_final", "확정 링크"), ("links_by_graph_llm", "그중 Graph LLM이 고른 것"),
    ("links_by_rule_fallback", "그중 규칙 fallback이 고른 것"), ("n_dropped_by_graph", "Graph LLM 결정으로 drop"),
    ("n_removed_cleanup", "cleanup에서 제거"), ("n_rejected_llm_outputs", "규칙이 거절한 Graph LLM 출력"),
    ("task_parts_covered", "완료 상태 중 최종 계획이 지키는 것"), ("task_parts_total", "완료 상태 수"),
    ("needs_served", "Stage 1 need 중 해결된 것"), ("needs_total", "Stage 1 need 묶음 수"),
    ("makespan_min", "전체 소요 시간 (분)"), ("deadline_ok", "deadline 안인가"), ("llm_calls", "LLM 호출 수")]
metrics3 = table(["지표", "값", "뜻"], [[code(k), e(m3.get(k)), v] for k, v in METRIC_NOTES], cls="small")

# ---- example 2 tables
robots1 = table(["로봇", "방", "몸", "숨은 물건"],
                [[f"<b>{r['id']}</b>", e(r["room"]), "<span class=nw>이동형</span>" if r["mobile"] else "<b class=nw>고정형</b>",
                  e(r["hidden"].replace(chr(10), ", ")) or '<span class="muted">—</span>'] for r in T1["robots"]])
tidy1 = [x for x in T1["events"] if x["stage"] == "plan" and x["what"] != "broadcast"]
p1 = T1["proposal"]
ans1 = table(["답", "로봇", "요청", "유형", "코드 메모"],
             [[e(z["step"]), e(z["by"]), e(z["for"]), e(z["type"]),
               e(T1["graph"]["nodes"][z["step"]].get("note") or "—")] for z in p1["added_steps"]], cls="small")
g1 = T1["report"]["graph_llm_output"]
g1_show = {k: g1[k] for k in ("think", "states", "choices") if k in g1}

# ================================================================================================
CSS = """
@page { size: A4; margin: 17mm 16mm 18mm 16mm; }
* { box-sizing: border-box; }
body { font-family: 'Malgun Gothic', 'NanumGothic', sans-serif; color: #1f2933; font-size: 10pt;
       line-height: 1.62; margin: 0; }
h1 { font-size: 21pt; margin: 0 0 4mm; letter-spacing: -0.3px; }
h2 { font-size: 14.5pt; margin: 9mm 0 3mm; padding-bottom: 1.5mm; border-bottom: 1.5px solid #1f2933;
     break-after: avoid; }
h3 { font-size: 11.5pt; margin: 6mm 0 2mm; color: #1f2933; break-after: avoid; }
h4 { font-size: 10pt; margin: 4mm 0 1.5mm; color: #2f6fb3; break-after: avoid; }
p { margin: 1.5mm 0 2.5mm; }
ul, ol { margin: 1mm 0 3mm; padding-left: 6mm; }
li { margin: 0.6mm 0; }
code { font-family: Consolas, 'D2Coding', monospace; font-size: 8.8pt; background: #f1f4f7; padding: 0 1mm;
       border-radius: 2px; }
pre { font-family: Consolas, monospace; font-size: 7.6pt; line-height: 1.42; background: #f6f8fa;
      border: 1px solid #e1e6eb; border-radius: 3px; padding: 2.5mm 3mm; white-space: pre-wrap;
      word-break: break-word; margin: 2mm 0 3mm; }
pre.plan { font-size: 8.4pt; background: #fbfcfd; }
table { border-collapse: collapse; width: 100%; margin: 2mm 0 3.5mm; font-size: 8.8pt; break-inside: auto; }
th { white-space: nowrap; background: #eef2f6; text-align: left; font-weight: 700; padding: 1.4mm 2mm; border-bottom: 1.2px solid #b9c3cd; }
td { padding: 1.3mm 2mm; border-bottom: 1px solid #e3e7ec; vertical-align: top; }
tr { break-inside: avoid; }
table.small { font-size: 7.9pt; }
.muted { color: #8a96a3; }
.nw, td:first-child { white-space: nowrap; }
.t { font-family: Consolas, monospace; font-size: 7.8pt; font-weight: 700; padding: 0 1mm; border-radius: 2px; color: white; }
.t-LOCAL { background: #8a96a3; } .t-ASK_HELP { background: #d48a1f; } .t-RECEIVE { background: #c8553d; }
.t-HELP { background: #2f6fb3; } .t-PASS { background: #3f8f5c; }
.box { border: 1px solid #d5dde5; border-left: 3.5px solid #2f6fb3; background: #f7f9fc; padding: 2.5mm 3.5mm;
       margin: 3mm 0; border-radius: 2px; break-inside: avoid; break-after: avoid; }
.box.ex { border-left-color: #d48a1f; background: #fdf9f2; }
.box.warn { border-left-color: #c8553d; background: #fcf5f3; }
.box b.lab { display: block; margin-bottom: 1mm; }
.fig { margin: 3mm 0 4mm; text-align: center; break-inside: avoid; }
.fig img { width: 100%; }
.fig .cap { font-size: 8.4pt; color: #5b6774; margin-top: 1mm; }
.cover { height: 250mm; display: flex; flex-direction: column; justify-content: center; }
.cover .sub { font-size: 12pt; color: #4b5763; margin-bottom: 10mm; }
.cover .meta { font-size: 9.5pt; color: #5b6774; line-height: 1.8; }
.pb { break-before: page; }
.toc { font-size: 10pt; line-height: 1.9; }
.two { display: grid; grid-template-columns: 1fr 1fr; gap: 4mm; }
.kv td:first-child { width: 30%; font-weight: 700; }
"""

doc = f"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><title>CDA-1129 방법론과 코드 로직</title>
<style>{CSS}</style></head><body>

<section class="cover">
  <h1>CDA-1129<br>다중 로봇 협업 계획 파이프라인</h1>
  <div class="sub">방법론과 코드 로직 — 한 task를 따라가며 보는 단계별 설명</div>
  <div class="meta">
    대상: 팀원, 지도교수<br>
    코드: <code>CDA-1129/</code> (core, stage1_offer, stage2_local_plan, stage3_edge_proposal, stage4_alignment, render, pipeline)<br>
    실행: <code>experiment/run_cda1129.py</code> (데이터 로더: <code>experiment/loader.py</code>)<br>
    기준 시점: 2026-12-05의 작업 트리 (커밋 전 변경 포함)<br><br>
    예시 1 — task3 (화상회의 준비, 로봇 4대): 실제 실행에서 기록된 LLM 응답을 현재 코드로 다시 처리한 결과<br>
    예시 2 — task1 (늦잠, 출근 준비, 로봇 4대): 설명용으로 작성한 LLM 응답을 현재 코드로 처리한 결과
  </div>
</section>

<section class="pb">
<h2>목차</h2>
<div class="toc">
1. 한눈에 보기 — 문제, 원칙, 4단계 구조<br>
2. 입력과 데이터 모델 — 로봇, 단계(Node), 엣지, 동사 사전<br>
3. 예시 1 소개 — task3 화상회의 준비<br>
4. Stage 1 Offer — 각 로봇이 할 수 있는 것과 보이는 것<br>
5. Stage 2 Local Plan — 각 로봇의 자기 계획<br>
6. Stage 3 Edge Proposal — 요청에 대한 답과 후보 엣지<br>
7. Stage 4 Graph Alignment — 그래프 분석, Graph LLM, 규칙 검증, 정리, 스케줄<br>
8. 출력 — 계획 문장, 리포트, 지표<br>
9. 예시 2 — task1 출근 준비, 전체 흐름 한 번에<br>
10. 설계 원칙과 현재 한계<br>
부록 A. 파일과 함수 지도 · 부록 B. 실행 방법
</div>

<h2>1. 한눈에 보기</h2>
<p><b>문제.</b> 집 안 여러 방에 흩어진 로봇들(고정형 그리퍼, 이동형 로봇)이 자연어 task 하나
(“화상회의가 5분 뒤인데 방이 어둡다. 책상과 배경을 정리하고 마실 것을 가져다줘”)를 deadline 안에 함께 끝내는
<b>공동 계획(joint plan)</b>을 만든다. 각 로봇은 자기 방의 이미지 두 장만 본다.</p>
<p><b>핵심 원칙: “LLM이 결정하고, 규칙이 검증한다.”</b> 무엇을 할지, 누구와 협업할지, 무엇이 중복인지는 LLM이 판단한다.
코드는 그 판단이 형식과 물리 조건(고정형 로봇은 움직일 수 없다, 없는 물건은 쓸 수 없다, 순환 의존은 안 된다 등)을
지키는지만 검사하고, 어긴 것은 이유와 함께 기록한다. 코드가 계획을 새로 쓰거나 task별 단어 목록으로 판단하지 않는다.</p>

<div class="fig"><img src="fig/pipeline.png"><div class="cap">그림 1. 4단계 구조. Stage 1–3은 로봇마다 병렬로 LLM을 부르고,
Stage 4는 그래프 전체를 놓고 한 번 부른다. 로봇이 N대면 LLM 호출은 최대 3N + 1번이다 (예시 1: 4 + 4 + 4 + 1 = 13번).</div></div>

{table(["단계", "누가", "입력", "출력", "코드가 하는 일"], [
    ["1 Offer", "로봇별 LLM (이미지 포함)", "task, main room, 자기 몸, 이미지, 숨은 물건",
     "can_do, can_help, need_from_others, has_items, see_items, room_state", "길이 제한, 이동형 has→see 이동, 숨은 물건을 see에 넣기"],
    ["2 Local Plan", "로봇별 LLM", "자기 offer + 다른 로봇들의 offer", "goals, steps (LOCAL / RECEIVE / ASK_HELP)",
     "형식·물리 모순 단계 제거, 잘못된 인덱스 정리, id 부여"],
    ["3 Edge Proposal", "로봇별 LLM", "모든 로봇의 계획, 나에게 온 요청", "답(PASS / HELP) → 후보 엣지",
     "답의 형식·물건 출처 확인, 유형 변환, 아무도 답 안 한 요청에 초안"],
    ["4 Graph Alignment", "코드 + Graph LLM 1회 + 코드", "계획 그래프를 글로 쓴 것",
     "완료 상태, 중복, 링크, drop, ORDER", "분석 → 검증 → 정리(cleanup) → 스케줄 → 리포트"],
])}

<h2>2. 입력과 데이터 모델</h2>
<h3>2.1 입력 (loader → TaskConfig)</h3>
<p><code>experiment/loader.py</code>가 데이터 폴더에서 task 하나를 읽어 <code>TaskConfig</code>(core.py)를 만든다.</p>
{table(["필드", "내용", "출처"], [
    [code("task"), "자연어 task 문장", "task.json"],
    [code("deadline_min"), "제한 시간(분)", "실행 인자 / task"],
    [code("main_room"), "task의 결과가 모이는 방. task.json의 rooms 중 <code>main_room: true</code>인 방", "task.json"],
    [code("agents[i].room / mobile"), "로봇이 있는 방, 이동 가능 여부", "robot 배치 데이터"],
    [code("agents[i].capability"), "“CAN: … CANNOT: …” 형태의 능력 문장 (예: PickupLightObject, PourObject)", "robot.json"],
    [code("agents[i].images"), "그 로봇 방의 이미지 (기본 <code>image/downscale/</code>)", "image 폴더"],
    [code("agents[i].instruction"), "보이지 않는 곳의 물건 (예: “Egg (in Fridge)”)", "hidden info"],
])}
<h3>2.2 단계(Node)와 id</h3>
<p>계획의 모든 단계는 <code>Node</code> 하나다. id는 <code>r{{로봇번호}}_s{{순번}}</code> (예: <code>r1_s3</code> = R1의 세 번째 단계).
Stage 3에서 추가된 답 단계도 그 로봇 번호로 이어서 번호를 받는다.</p>
{table(["유형", "쓰는 단계", "뜻", "주요 필드"], [
    ['<span class="t t-LOCAL">LOCAL</span>', "Stage 2", "자기가 직접 하는 일", "text, room(다른 방이면), serves(목표 번호)"],
    ['<span class="t t-RECEIVE">RECEIVE</span>', "Stage 2", "특정 로봇에게서 물건을 받음", "item, target(주는 로봇), enables(그 물건을 쓰는 내 다음 단계)"],
    ['<span class="t t-ASK_HELP">ASK_HELP</span>', "Stage 2", "누군가 와서 해 달라는 요청 (로봇 이름은 쓰지 않음)", "text, condition(필요한 능력), enables"],
    ['<span class="t t-PASS">PASS</span>', "Stage 3", "RECEIVE에 대한 답: 물건을 건넴", "item, target, after/source(물건을 만드는 내 단계)"],
    ['<span class="t t-HELP">HELP</span>', "Stage 3", "ASK_HELP에 대한 답: 그 방에 가서 일을 함", "item(옮기는 물건), after/source, note"],
])}
<p>Node에는 이 밖에 <code>origin</code>(plan / stage3 / center), <code>status</code>(active / dropped / removed),
<code>status_reason</code>(왜 빠졌는지), <code>t_start / t_end</code>(스케줄 결과)가 있다. 단계는 지워지지 않고 상태만 바뀌므로
리포트에서 모든 결정을 추적할 수 있다.</p>
<h3>2.3 엣지</h3>
{table(["엣지", "만드는 곳", "뜻"], [
    [code("SEQ"), "코드", "한 로봇 안의 순서와 의존 (LOCAL 순서, 요청 → 그 요청을 기다리는 단계, 답 → after 단계)"],
    [code("TRANSFER"), "Stage 3 후보 → Stage 4 확정", "PASS → RECEIVE (물건 전달)"],
    [code("HELP"), "Stage 3 후보 → Stage 4 확정", "ASK_HELP → HELP → 요청이 enables한 단계"],
    [code("ORDER"), "Graph LLM 또는 규칙", "다른 로봇의 단계를 기다려야 할 때 (링크로 표현되지 않는 대기)"],
])}
<h3>2.4 동사 사전 (capability → 동사)</h3>
<p>단계 문장은 <code>“&lt;동사&gt; &lt;물건&gt; [with/into &lt;도구&gt;] [on/in &lt;장소&gt;]”</code> 형태다. 동사는 그 로봇의
capability에서만 나온다 (<code>CAPABILITY_VERBS</code>, stage1_offer.py). 동사가 없는 일은 그 로봇이 할 수 없는 일이고,
다른 로봇에게 요청해야 한다. 이 사전은 task와 무관한 일반 규칙이다.</p>
{table(["capability", "동사"], [
    ["PickupLightObject / PickupHeavyObject", "pick_up, put_down, tidy (정리 = 물건을 집어 제자리에 두기)"],
    ["PourObject", "pour, fill"], ["SliceObject", "slice"], ["OpenCloseObject", "open, close"],
    ["ToggleObject", "turn_on, turn_off"], ["CleanObject", "clean (= 더러운 물건 씻기)"], ["CookObject", "cook"],
    ["PushFurniture", "push"], ["PassReceiveObject", "pass"], ["can_navigate (이동형)", "bring"],
], cls="small")}
</section>

<section class="pb">
<h2>3. 예시 1 소개 — task3 화상회의 준비</h2>
<div class="box ex"><b class="lab">Task</b>{e(T3["task"])}<br>
deadline {T3["deadline"]}분 · main room: <b>{e(T3["main_room"])}</b></div>
{robots3}
<p>이 예시의 LLM 응답은 2026-12-05 실제 실행(<code>--task task3_abstract --n-robots 4 --testing</code>)에서 기록된 것이다.
그 응답을 현재 코드에 MockLLM으로 다시 넣어 모든 규칙 단계를 재현했다. 따라서 표의 코드 처리 결과는 현재 코드의 동작이고,
Stage 4 입력 글(7.2절)에는 실행 뒤에 추가된 표시(<code>same room / travels from …</code>)가 들어 있다.</p>
<p>이후 각 장은 같은 순서로 구성한다: <b>무엇을 하나 → 입력 → LLM에게 주는 규칙 → 코드가 하는 일 → 예시 1에서 실제로 일어난 일.</b></p>

<h2>4. Stage 1 — Offer</h2>
<p><b>무엇을 하나.</b> 각 로봇이 자기 방 이미지를 보고, 이 task에 대해 <i>할 수 있는 것</i>과 <i>남에게 필요한 것</i>,
<i>보이는 물건</i>을 팀에 알린다. 계획이 아니라 가능성의 목록이다. 모든 로봇이 동시에 실행한다 (<code>make_offer</code>).</p>
<h3>4.1 LLM에게 주는 것</h3>
<ul>
<li><b>몸 정보</b>(코드가 채움): 방, 이동 여부, capability 문장, 내 동사 목록, 팀 동사 목록.</li>
<li><b>MAIN ROOM 문장</b>: “task의 결과는 main room으로 간다. task의 ‘me / my / the room’은 그 방을 가리킨다.
모든 물건은 <i>장소</i>에서 끝난다 (사람에게 건네지 않는다).” 사람(user, person)이라는 말은 프롬프트에 쓰지 않는다.</li>
<li><b>물건 지식의 출처는 둘뿐</b>: 이미지에 보이는 것, 그리고 “보이지 않는 곳” 안내. 추측한 물건은 쓰지 않는다.</li>
<li><b>항목 형식</b>: 한 항목 = 동사 하나 + 물건 하나 (예: <code>pick_up apple</code>). can_do / can_help는 내 동사만,
need_from_others는 팀 동사만 쓴다. 누가 해야 하는지(로봇 이름)는 쓰지 않는다.</li>
<li><b>물건 목록은 손이 닿는지로 나눈다</b>:
  <ul><li>이동형: <code>has_items</code>는 항상 비우고, 방에 보이는 모든 물건을 <code>see_items</code>에.</li>
  <li>고정형: 팔이 닿는 물건은 <code>has_items</code>, 보이지만 닿지 않는 물건은 <code>see_items</code>.</li>
  <li>가구, 표면, 용기(책상, 선반, 서랍 등)도 넣는다. 뒤 단계가 물건을 놓을 장소 이름으로 쓰기 때문이다.</li></ul></li>
<li><b>room_state</b>: 이미지에서 task와 관련된 상황 최대 3개 (예: “the room is dark”).</li>
</ul>
<h3>4.2 코드가 하는 일 (<code>make_offer</code>)</h3>
<ol>
<li>목록 길이 제한: can_do 10, can_help 2, need 5, has/see 각 15, room_state 3.</li>
<li>이동형 로봇의 <code>has_items</code>에 뭔가 있으면 <code>see_items</code>로 옮기고 비운다 (몸의 규칙이므로 코드가 강제).</li>
<li>숨은 물건(데이터)은 <code>has_items</code>에서 빼고 <code>see_items</code>에 넣는다. 고정형은 닿지 않고, 이동형은 열어서 꺼낼 수 있다.</li>
</ol>
<div class="box ex"><b class="lab">예시 1에서 일어난 일</b>
R1(부엌, 고정형)의 LLM은 <code>has_items</code>에 {lst(r1raw.get("has_items", []))}를 적었다.
그런데 Lettuce는 데이터상 싱크대 안에 숨은 물건이다. 그래서 코드가 has_items에서 빼고
see_items로 옮겼다 (Pot, Egg도 숨은 물건이라 see_items에 추가). 최종 offer는 아래와 같다.</div>
{offers3}
<p>네 로봇 모두 need_from_others에 “background 정리”를 적었다는 점을 기억해 두자. 이 일은 끝까지 아무도 계획하지 않는다 (10장).</p>
</section>

<section class="pb">
<h2>5. Stage 2 — Local Plan</h2>
<p><b>무엇을 하나.</b> 각 로봇이 자기 offer와 <i>다른 로봇들의 offer</i>를 보고 자기 몫의 계획을 쓴다. 모든 로봇이 동시에 쓰므로
서로의 계획은 아직 모른다. 겹치는 일은 Stage 4가 정리한다 (<code>make_local_plan</code>).</p>
<h3>5.1 LLM에게 주는 규칙</h3>
<p>프롬프트는 <b>A. 꼭 지킬 것(hard constraints)</b>과 <b>B. 자유롭게 판단할 것</b>으로 나뉜다.</p>
<h4>A. 꼭 지킬 것</h4>
<ul>
<li>고정형은 자기 자리에서만 일하고 다른 방에 가지 않는다. 이동형은 task의 어느 방에서든 일할 수 있다 (<code>room</code> 필드).</li>
<li>CANNOT에 있는 능력은 쓰지 않는다.</li>
<li>물건은 손에 넣은 뒤에만 쓴다: 고정형은 자기 has_items, 이동형은 see_items(다른 방이면 그 방 로봇의 목록),
앞 단계가 만든 것, 또는 앞의 RECEIVE / ASK_HELP로 받은 것.</li>
<li>Stage 1에서 적은 need 중 task에 아직 필요한 것은 사라지면 안 된다. 직접 할 수 있으면 LOCAL로, 아니면 요청으로 계획에 남긴다.</li>
<li><b>단계 문장은 구체적으로</b>: 쓰는 물건(offer의 이름 그대로), 필요한 도구나 용기(예: 따르려면 담을 그릇),
물건이 끝나는 장소(그 방 로봇 offer에 있는 가구, 표면, 용기 + 방). “to the bedroom”처럼 방 이름만 쓰는 것은 장소가 아니다.
정리는 “어떤 물건을 어디에 놓는지”로 쓴다.</li>
<li>형식: 유형은 LOCAL / RECEIVE / ASK_HELP만 쓴다. RECEIVE는 item과 target 로봇이 필수다. ASK_HELP는 로봇 이름을 쓰지 않고
condition(필요한 능력)을 쓴다. enables는 그 요청을 기다리는 <i>나의 뒤쪽 LOCAL</i> 인덱스다.</li>
</ul>
<h4>B. 자유롭게 판단할 것</h4>
<ul>
<li>일을 어떻게 나누고 누구와 어떻게 협업할지 (여러 로봇을 거치는 전달, 미리 준비해 두기 등도 가능).</li>
<li><b>task를 나눠라</b>: task의 구절 하나하나가 한 부분이다. 다른 로봇이 더 적합한 부분(물건을 갖고 있음, 그 방에 있음,
can_do에 있음)은 그 로봇에게 맡기고, 아직 아무도 맡지 않은 부분을 고른다.</li>
<li><b>어디서 일할지</b>: 자기 방의 task 일부터 한다. 자기 방에 할 일이 없는 이동형은 task 일이 있는 방으로 가서 돕는다.
이때는 협업에 끼는 것이 주 업무다.</li>
</ul>
<h3>5.2 코드가 하는 일 (<code>tidy</code>)</h3>
<p>코드는 <b>형식이 깨진 단계와 몸으로 할 수 없는 단계만</b> 지운다. 비슷한 일이 겹쳐도 여기서는 지우지 않는다 (Stage 4의 일).</p>
{table(["검사", "처리"], [
    ["유형이 LOCAL / RECEIVE / ASK_HELP가 아님 (PASS / HELP 포함)", "단계 제거"],
    ["RECEIVE에 item이 없거나 target이 없는 로봇", "단계 제거"],
    ["LOCAL이 capability와 명백히 모순 (<code>_hard_conflict</code>)", "단계 제거"],
    ["고정형 로봇이 다른 방(<code>room</code>)을 적음", "단계 제거"],
    ["task에 없는 방 이름", "room을 지우고 자기 방으로"],
    ["serves(목표 번호)가 잘못됨", "단계는 남기고 메모 (“unlinked goal”)"],
    ["enables가 뒤쪽 LOCAL이 아님", "enables만 지우고 요청은 남김. Stage 4에서 그 로봇의 다음 관련 LOCAL이 이 요청을 기다림"],
    ["ASK_HELP에 target(로봇 이름)이 있음", "target을 지움"],
], cls="small")}
<p>남은 단계에 id를 붙이고 enables를 원래 인덱스에서 id로 바꾼다.</p>
<div class="box ex"><b class="lab">예시 1에서 일어난 일</b>
<ul style="margin:0">
<li>R2의 ASK_HELP “prepare a drink…”는 enables=1이었는데, 1번은 LOCAL이 아니라 RECEIVE라서 enables만 지웠다 (요청은 남김).</li>
<li>R4의 ASK_HELP “bring a drink…”는 serves가 null이라 “unlinked goal” 메모만 남겼다.</li>
<li>R3의 “turn_on the lamp in the bedroom”은 문장은 침실이지만 <code>room</code> 필드를 쓰지 않아 기록상 방은 욕실로 남았다.
문장과 필드가 다를 수 있다는 점은 한계로 적어 둔다.</li>
</ul></div>
{table(["id", "로봇", "유형", "문장", "추가 필드"], plan_rows(T3), cls="small")}
<p>벌써 겹침이 보인다. 음료를 R1(직접 준비), R2(받아서 배달), R4(요청)가 모두 계획했고, 조명은 R3와 R4가 둘 다 계획했다.
병렬로 계획하므로 이런 겹침은 정상이고, Stage 4가 정리한다.</p>
</section>

<section class="pb">
<h2>6. Stage 3 — Edge Proposal</h2>
<p><b>무엇을 하나.</b> 모든 계획이 공유된다. 각 로봇은 <i>다른 로봇의 요청</i> 중 자기가 해 줄 수 있는 것에 답한다.
답 하나는 내 계획에 단계 하나를 추가한다: RECEIVE에는 <span class="t t-PASS">PASS</span>, ASK_HELP에는 <span class="t t-HELP">HELP</span>.
각 답은 <b>후보 엣지</b>(새 단계 → 요청)가 된다. 여러 로봇이 같은 요청에 답할 수 있고, 누구를 고를지는 Stage 4가 정한다.</p>
<h3>6.1 누구에게 묻나 (<code>feasible_providers</code>, LLM 호출 전)</h3>
<ul>
<li>RECEIVE: 물건을 옮길 수 있는 로봇(둘 다 고정형이면 불가). 그중 그 물건을 가진 로봇이 있으면 그 로봇들만.</li>
<li>ASK_HELP: 이동 가능한 로봇 중, 요청의 첫 동사를 할 수 있는 로봇.</li>
<li>보여 줄 요청이 하나도 없는 로봇은 LLM을 부르지 않는다.</li>
</ul>
<h3>6.2 LLM에게 주는 규칙</h3>
<p>다음 네 가지가 <b>모두</b> 참일 때만 답한다.</p>
<ol>
<li>내 몸이 할 수 있다 (고정형은 HELP 불가, 고정형끼리 전달 불가).</li>
<li>물건이 실제로 있고 내가 얻을 수 있다: <code>item</code>과 <code>source</code>(그 물건이 있는 로봇 id, 또는 그것을 만드는 단계 id)를 쓴다.
고정형은 자기 has_items나 자기 단계만 쓸 수 있다.</li>
<li>task에 정말 필요하다.</li>
<li>이미 다른 단계가 하고 있지 않다.</li>
</ol>
<p>자기 방에 할 일이 거의 없는 이동형은 1–4를 통과하는 요청에 모두 답한다. 다른 로봇도 답할 것 같아도 답한다.
단계 문장에는 물건과 정확한 장소를 쓴다.</p>
<h3>6.3 코드가 하는 일 (<code>edge_proposal</code>)</h3>
{table(["검사", "처리"], [
    ["요청 id가 없거나, 자기 요청에 답함, 같은 요청에 두 번 답함", "답 거절 (기록)"],
    ["PASS로 ASK_HELP에 답함 (또는 HELP로 RECEIVE에)", "거절하지 않고 맞는 유형으로 변환, 메모 “type PASS read as HELP”"],
    ["source가 명백히 틀림 (그 로봇 목록에 물건이 없음, 고정형이 남의 물건을 가져옴)", "답 거절"],
    ["source를 안 썼고 단어 검사로도 확인 안 됨", "거절하지 않고 메모 “source unverified”. Graph LLM이 판단"],
    ["답 단계 추가 (<code>add_provider_step</code>)", "after = source가 내 단계면 그것, 아니면 물건 이름이 겹치는 내 마지막 단계 (물건이 생긴 뒤에 건네도록)"],
    ["kappa", "mutual: RECEIVE가 이 로봇을 target으로 지목함 / provider-only: 스스로 나섬"],
    ["아무도 답하지 않은 요청", "몸으로 할 수 있는 로봇마다 코드가 초안(code draft)을 만든다. 단, 요청의 물건을 어떤 로봇도 갖고 있지 않고 만들지도 않으면 만들지 않음"],
], cls="small")}
<div class="box ex"><b class="lab">예시 1에서 일어난 일</b>
<ul style="margin:0">
<li>R1의 요청 r1_s3 “커피를 침실 책상에” → R2, R3, R4가 모두 답했다. R2와 R4는 PASS로 적었지만 ASK_HELP의 답이라 HELP로 변환됐다.</li>
<li>R2의 RECEIVE r2_s2 “R1에게서 음료 받기” → R1이 PASS로 답했다 (R2가 R1을 지목했으므로 mutual).</li>
<li>R2의 r2_s1 “부엌에서 음료 준비”와 R4의 r4_s3 “음료 가져다줘”에는 아무도 답하지 않았다.
요청의 물건(“drink”)을 어떤 로봇의 목록에도, 물건을 다루는 어떤 단계에도 찾을 수 없어서 코드 초안도 만들지 않았다 (<code>no_draft</code>).</li>
</ul></div>
{answers3}
</section>

<section class="pb">
<h2>7. Stage 4 — Graph Alignment</h2>
<p>Stage 4만 중앙에서 한 번 실행된다. 순서는 다음과 같다: <b>4.1 그래프 만들기 → 4.2 그래프 분석 → 4.3 Graph LLM 1회 →
4.4 규칙 검증 → 4.5 정리(cleanup) → 4.6 스케줄.</b> 이 단계는 새 LOCAL을 만들지 않는다.
있는 단계 중에서 고르고, 지우고, 순서를 정할 뿐이다.</p>

<h3>7.1 그래프와 시간 모델 (4.1)</h3>
<p>노드는 모든 단계(Stage 3의 답 포함), 엣지는 로봇 안의 순서(SEQ)와 Stage 3의 후보 엣지다.
시간 모델은 단순하다 (<code>times</code>, list scheduling):</p>
<ul>
<li>모든 단계는 1분, ASK_HELP는 0분 (“지금 도와 달라”는 표시만).</li>
<li>한 로봇은 한 번에 한 단계만 한다. 다른 로봇에게 줄 답(PASS / HELP)을 자기 일보다 먼저 한다.</li>
<li>기다림은 의존 관계로만 생긴다: 자기 LOCAL 순서, 요청 → 그것을 기다리는 단계, PASS → RECEIVE,
ASK_HELP → HELP → 요청이 enables한 단계, 답 → after 단계, ORDER.</li>
<li><b>이동 시간은 세지 않는다.</b> 그래서 4.2에서 이동 여부를 글로 따로 표시한다.</li>
<li>의존에 순환이 생기는 링크는 받아들이지 않는다.</li>
</ul>
<div class="fig"><img src="fig/graph_task3.png"><div class="cap">그림 2. 예시 1의 계획 그래프. 위: Stage 4에 들어오는 그래프.
아래: 정렬 뒤 남은 그래프 (확정 링크 1개, 회색 ×는 drop 또는 제거된 단계).</div></div>

<h3>7.2 그래프 분석과 Graph LLM 입력 (4.2)</h3>
<p>코드는 요청마다 다음을 계산해 그래프를 글로 쓴다 (<code>analyse</code>, <code>graph_text</code>).</p>
<ul>
<li>후보 답마다: 답한 로봇, mutual / provider-only, <b>same room 또는 travels from …</b>, 옮기는 물건과 출처,
코드 메모(변환, source unverified, code draft), 그 답을 고르면 그 로봇과 전체 계획이 몇 분에 끝나는지.</li>
<li>“if unserved, removed”: 이 요청에 링크가 없으면 함께 사라지는 단계들.</li>
<li>Graph summary: 모든 후보를 썼을 때 로봇별 종료 시간, 최장 체인, deadline 초과 여부,
<b>같은 일일 수 있는 단계</b>(다른 로봇들의 단계에 같은 동사+물건이 나오는 경우).</li>
</ul>
<div class="box ex"><b class="lab">예시 1의 Graph LLM 입력 (R1 부분과 요약만 발췌)</b></div>
{pre(gi_r1.strip())}
{pre(gi_sum.strip())}

<h3>7.3 Graph LLM이 하는 판단 (4.3)</h3>
<p>Graph LLM은 그래프 전체를 보고 한 번에 다음을 낸다. 출력 순서 자체가 생각 순서다.</p>
<ol>
<li><b>think</b>: 2–4문장. 어떤 일이 두 번 나오는지, 어떤 요청이 중요한지, 누가 놀고 있는지.</li>
<li><b>states (완료 상태)</b>: 계획을 머릿속으로 시간 순서대로 따라가며, 누가 무엇을 들고 있고 무엇이 어디에 놓이는지 추적한다.
<i>코드로 실행하는 시뮬레이션이 아니다.</i> 그다음 task의 구절마다 끝났을 때의 상태
(예: “cup of coffee on the desk in the bedroom”)와 그 상태를 만드는 <b>체인 하나</b>(<code>by</code>)를 쓴다.
같은 상태를 또 만드는 다른 단계는 <code>also_by</code>에 쓴다.
둘 다 할 수 있으면 그 방에 있는 로봇을 남기고, 한 로봇에 일이 몰리면 같은 방의 노는 로봇에게 나눈다.</li>
<li><b>same_work</b>: 같은 일 묶음과 남길 단계(<code>keep</code>).</li>
<li><b>choices</b>: 요청마다 후보 하나 또는 null. 한 답은 한 요청에만, 한 물건은 한 번만 줄 수 있다.
이동이 적은 답(same room)을 우선한다.</li>
<li><b>drops</b>: duplicate(무엇의 중복인지), unneeded(그 요청 없이도 뒤 단계가 가능), constraint(자기 몸의 한계를 어김).</li>
<li><b>orders</b>: 다른 로봇의 단계를 기다려야 하는데 링크로 표현되지 않는 경우.</li>
</ol>
<div class="box ex"><b class="lab">예시 1의 Graph LLM 출력 (think 제외)</b></div>
{pre(cjson(g3_show))}
</section>

<section class="pb">
<h3>7.4 규칙 검증 (4.4, <code>apply_llm</code> → <code>apply_default</code>)</h3>
<p>Graph LLM의 출력을 아래 순서로 적용한다. 규칙은 판단을 새로 하지 않고, 형식과 물리 조건만 검사한다.
어긴 것은 거절하고 기록한다.</p>
{table(["순서", "항목", "규칙"], [
    ["1", "states", "<code>by</code> 체인의 단계는 <b>보호</b>된다: 뒤에서 이 단계를 drop하라는 출력은 거절한다 (states가 drops보다 우선)."],
    ["2", "also_by", "각 단계를 그 state 체인의 마지막 활성 단계의 중복으로 drop한다. 요청이 drop되면 그 요청의 답들은 cleanup에서 빠진다."],
    ["3", "same_work", "keep 외의 단계를 keep의 중복으로 drop한다. 요청과 그 답은 중복이 아니라 후보 관계라 건너뛴다. keep이 null이면 아무것도 하지 않는다 (오류로 보지 않음)."],
    ["4", "drops", "이미 drop된 단계는 조용히 넘긴다. duplicate는 다른 활성 단계를 가리켜야 하고 요청-답 쌍이면 안 된다. unneeded는 요청에만, 이유가 필요하다. 요청에 대한 constraint drop은 <b>choice null로 읽는다</b>."],
    ["5", "choices", "엣지 <code>src->dst</code>가 요청 id보다 우선한다 (LLM이 요청 id를 잘못 써도 엣지로 바로잡고 기록). 후보가 아니거나, 그 요청에 이미 링크가 있거나, 답이 다른 요청에 이미 쓰였거나, 몸이 안 되거나(<code>body_ok</code>), 순환이 생기면 거절한다. null은 LLM의 결정으로 존중한다."],
    ["6", "섞인 체인", "state 체인에 자기 요청과 <i>다른 요청</i>의 답이 섞여 있으면, 같은 상태를 두 번 배달하는 것이다. 다른 요청을 중복으로 drop하고 체인을 올바른 답으로 고쳐 읽는다 (<code>_mixed_chains</code>)."],
    ["7", "orders", "두 단계가 활성이고 서로 다른 로봇이어야 한다. 순환이 생기면 거절한다."],
    ["8", "자동 ORDER", "요청이 중복으로 drop되면, 그 요청을 기다리던 단계가 대신 중복 원본을 기다리게 ORDER를 추가한다. 단, 다른 로봇의 RECEIVE와 중복인 RECEIVE면 물건이 그 로봇에게 가므로, 그 물건을 쓰는 이 로봇의 뒤 단계를 제거한다."],
    ["9", "결정 안 된 요청", "LLM이 빠뜨렸거나 LLM의 선택이 거절된 요청은, 규칙을 통과하는 가장 좋은 후보로 연결한다 (<code>rule_fallback</code>: mutual 먼저, 그다음 계획이 가장 일찍 끝나는 후보). 후보가 없으면 미해결로 남긴다."],
], cls="small")}
<div class="box ex"><b class="lab">예시 1에서 일어난 일</b>
<ul style="margin:0">
<li><b>states</b>: 세 상태(책상 정리, 조명, 커피 배달)의 체인이 보호됐다. also_by로 R3의 조명 r3_s1이 R4의 r4_s2의 중복으로 drop됐다.</li>
<li><b>same_work</b>: “음료 배달” 묶음에서 r1_s3을 남기고 R2의 r2_s3, R4의 요청 r4_s3을 drop했다.</li>
<li><b>drops</b>: r3_s1(이미 drop됨)과 r2_s3(이미 drop됨)은 조용히 넘겼다. R2의 요청 두 개는 unneeded로 drop됐다.</li>
<li><b>choices</b>: r1_s3 ← R4의 HELP r4_s4로 연결. r2_s1의 null은 그 요청이 이미 drop돼서 무시됐다.</li>
</ul></div>
{drops3}

<h3>7.5 정리 (4.5, <code>cleanup</code>)</h3>
<p>바뀌는 것이 없을 때까지 반복한다. 모든 제거에는 이유가 기록된다.</p>
<ul>
<li>끝점이 사라진 링크는 끊는다. 그 요청이 아직 살아 있으면 미해결로 둔다.</li>
<li>답 단계(PASS / HELP)의 <code>source</code>가 제거됐으면 그 답도 제거한다. <code>after</code>가 추측으로만 걸린 대기였다면
대기만 풀고 단계는 남긴다.</li>
<li>어떤 링크에도 쓰이지 않은 답 단계는 제거한다 (“answer added in Stage 3, not chosen”).</li>
<li>링크를 받지 못한 요청은 제거하고, 그 요청이 enables한 단계도 함께 제거한다. RECEIVE면 그 물건을 쓰는 같은 로봇의 뒤 LOCAL도 제거한다.</li>
<li>보고만 하는 것(제거하지 않음): 어떤 답의 재료였는데 그 답이 모두 제거돼서 결과가 쓰이지 않게 된 단계.
state 체인 안의 단계는 쓰이는 것으로 본다.</li>
</ul>
{removed3}

<h3>7.6 스케줄 (4.6)</h3>
<p>끝점이 제거된 ORDER를 지운 뒤 7.1의 시간 모델로 각 단계의 시작·끝 시각을 정한다.</p>
<div class="fig"><img src="fig/gantt_task3.png"><div class="cap">그림 3. 예시 1의 최종 스케줄. 3분, deadline 5분 안.
R2와 R3는 중복 단계가 모두 정리되어 할 일이 없다.</div></div>
</section>

<section class="pb">
<h2>8. 출력 — 계획 문장, 리포트, 지표</h2>
<h3>8.1 공동 계획 문장 (<code>render</code>)</h3>
<p>시각별로 묶어 한 문장씩 쓴다. 렌더 규칙은 다음과 같다.</p>
<ul>
<li>HELP: 물건을 옮기는 일이면 요청한 로봇의 방으로 먼저 간다고 쓰고(“Go to the kitchen and …”), 그 자리의 일이면
문장에 방이 이미 있을 때 “go to”를 붙이지 않는다. 끝에 “for R1”을 붙인다.</li>
<li>RECEIVE: 실제로 준 로봇의 이름으로 쓴다 (계획에 “from R1”이라 썼어도 R4가 줬으면 “from R4”).</li>
<li>다른 방의 LOCAL: 그 방에 처음 들어갈 때만 “Go to the … and”를 붙인다.</li>
</ul>
<div class="box ex"><b class="lab">예시 1의 최종 계획</b></div>
{pre(final_plan(T3), "plan")}
<h3>8.2 리포트</h3>
{table(["리포트", "내용"], [
    ["Task coverage", "Graph LLM의 완료 상태를 최종 그래프에서 다시 확인한다. covered(체인이 모두 살아 있음) / broken(체인 일부가 빠짐) / unplanned(아무 단계도 없음)"],
    ["Robot goal coverage", "각 로봇이 스스로 적은 목표를 활성 단계가 하는지"],
    ["Team needs never served", "Stage 1 need_from_others 중 최종 계획에서 아무도 하지 않는 것. 계획된 적도 없는지, 계획됐다가 빠졌는지 구분"],
    ["Unresolved requests", "링크를 받지 못한 요청과 그 이유"],
    ["Dropped / Removed", "Graph LLM 결정으로 drop된 단계, cleanup에서 제거된 단계와 이유"],
    ["Rejected / Corrected", "규칙이 거절한 Graph LLM 출력, id를 바로잡아 읽은 출력"],
    ["Steps whose result is no longer used", "재료로 쓰이던 답이 모두 사라진 단계 (보고만)"],
], cls="small")}
<div class="box ex"><b class="lab">예시 1의 task coverage와 team needs</b></div>
{pre(section(T3["joint_plan_text"], "### Report: task coverage").strip() + chr(10) + chr(10) + section(T3["joint_plan_text"], "### Team needs never served").strip())}
<h3>8.3 지표 (<code>metrics</code>, 예시 1 값)</h3>
{metrics3}
</section>

<section class="pb">
<h2>9. 예시 2 — task1 출근 준비, 전체 흐름 한 번에</h2>
<div class="box warn"><b class="lab">이 예시에 대하여</b>
LLM 응답은 흐름을 보여 주려고 작성한 예시다 (실제 API 실행 아님). 로봇 배치, 숨은 물건, 그리고 LLM 응답 뒤의 모든 처리는
현재 코드가 실제로 낸 결과다.</div>
<div class="box ex"><b class="lab">Task</b>{e(T1["task"])}<br>deadline {T1["deadline"]}분 · main room: <b>{e(T1["main_room"])}</b></div>
{robots1}

<h3>Stage 1 — Offer</h3>
<p>R1(부엌, 고정형)은 빵과 토스터를 has_items에 둔다. 숨은 물건 {lst(T1["offers"]["R1"]["see_items"][2:])}은 코드가 see_items로 넣는다
(고정형은 닿지 않음). R2는 거실의 노트북과 열쇠, R4는 침실의 휴대폰을 본다. R3(욕실)는 task와 관련된 물건이 없다.</p>
{table(["로봇", "has_items", "see_items", "need_from_others"],
       [[f"<b>{a}</b>", lst(o["has_items"]), lst(o["see_items"]), lst(o["need_from_others"])] for a, o in T1["offers"].items()],
       cls="small")}

<h3>Stage 2 — Local Plan</h3>
<p>R1은 토스트를 만들고 옮겨 달라고 요청한다. 그런데 거실 탁자에 토스트를 놓는 단계도 직접 썼다. 고정형이 다른 방을 적었으므로
코드가 그 단계를 지웠다 ({e("; ".join(f"{x['what']}: {x['why']}" for x in tidy1))}).
R3는 자기 방에 할 일이 없어 R1에게서 토스트를 받아 거실에 놓겠다고 계획했다. R1의 요청과 같은 일이다.</p>
{table(["id", "로봇", "유형", "문장", "추가 필드"], plan_rows(T1), cls="small")}

<h3>Stage 3 — Edge Proposal</h3>
<p>R1의 요청 r1_s3에 R2, R3, R4가 답했다. R4는 PASS로 적었지만 HELP로 변환됐다. R1은 R3의 RECEIVE에 PASS로 답했다.</p>
{ans1}

<h3>Stage 4 — Graph Alignment</h3>
<p>Graph LLM은 토스트 상태를 R1의 요청 체인 + R3의 HELP로 만들고, R3 자신의 RECEIVE 체인(r3_s1, r3_s2)을 <code>also_by</code>로 적었다.
R2와 R4는 이미 업무 물건을 옮기고 있고 R3만 놀고 있으므로 R3에게 배달을 맡겼다.</p>
{pre(cjson(g1_show))}
<p>규칙은 also_by의 두 단계를 중복으로 drop했고, cleanup은 선택되지 않은 답 세 개(R1의 PASS, R2와 R4의 HELP)를 제거했다.</p>
<div class="fig"><img src="fig/graph_task1.png"><div class="cap">그림 4. 예시 2의 계획 그래프 (위: 입력, 아래: 결과).</div></div>
<h3>최종 계획</h3>
{pre(final_plan(T1), "plan")}
<div class="fig"><img src="fig/gantt_task1.png"><div class="cap">그림 5. 예시 2의 최종 스케줄. 3분, deadline 10분 안.</div></div>
{pre(section(T1["joint_plan_text"], "### Report: task coverage").strip())}
<p>R3의 자기 목표(“toast on the coffee table”)는 “uncovered”로 나온다. R3가 실제로 토스트를 옮기지만, 그 일을 하는 단계가
Stage 3에서 추가된 HELP라서 R3가 Stage 2에서 적은 목표 번호와 연결되지 않기 때문이다. 목표 커버리지는 로봇이 스스로 적은 목표
기준이고, task 기준 판단은 위의 task coverage가 맡는다.</p>
</section>

<section class="pb">
<h2>10. 설계 원칙과 현재 한계</h2>
<h3>10.1 설계 원칙</h3>
<ul>
<li><b>LLM이 결정하고 규칙이 검증한다.</b> 규칙은 형식, 몸, 물건 출처, 순환만 본다. 규칙이 계획을 다시 쓰지 않는다.</li>
<li><b>task별 단어 목록을 쓰지 않는다.</b> 코드가 쓰는 단어는 capability에서 나온 일반 동사와 옮기기 동사(bring, put 등)뿐이다.</li>
<li><b>의미 있는 일을 조용히 지우지 않는다.</b> 모든 drop과 제거는 이유와 함께 기록된다. 다음과 같은 장치로 불필요한 손실을 줄인다:
LLM이 빠뜨린 요청의 fallback 연결, 잘못된 id 바로잡기, 출처 미확인은 거절 대신 메모, state 체인 보호.</li>
<li><b>사람을 언급하지 않는다.</b> 로봇끼리의 세팅이며, 물건은 main room의 장소에 놓는다.</li>
<li><b>Stage 4는 새 LOCAL을 만들지 않는다.</b> 협상(답, 선택)은 있어도 일을 새로 배정하지는 않는다.</li>
</ul>
<h3>10.2 Ablation (논문 비교용, <code>pipeline.py</code>)</h3>
{table(["설정", "뜻"], [
    [code("share_offers=False"), "no offer: Stage 2가 다른 로봇의 offer를 보지 않음"],
    [code("use_edge_proposal=False"), "no edge proposal: 로봇이 답하지 않고, 코드가 가능한 모든 답을 초안으로 만들어 Graph LLM이 중앙에서 고름"],
    [code("use_graph_llm=False"), "no graph reasoning: 규칙만. 요청마다 로봇 순서상 규칙을 통과하는 첫 답을 연결, drop·order 없음"],
])}
<h3>10.3 현재 한계 (예시에서 관찰된 것)</h3>
<ul>
<li><b>아무도 계획하지 않은 task 부분은 채워지지 않는다.</b> 예시 1에서 “배경 정리”는 네 로봇 모두 필요하다고 적었지만 아무도 계획하지 않았다.
Stage 4는 일을 새로 만들지 않으므로 리포트에만 나온다. 현재 대응은 Stage 2의 “need는 사라지지 않게”와
“할 일이 없으면 협업이 주 업무”라는 문장이다 (효과는 실제 실행으로 확인 필요).</li>
<li><b>병렬 Stage 2 때문에 같은 일이 여러 번 계획된다.</b> 특히 음료처럼 쉬워 보이는 일에 몰린다. 정리는 Stage 4의 states / also_by에 의존한다.</li>
<li><b>시간 모델에 이동 시간이 없다.</b> 다른 방에서 오는 HELP도 1분이다. 이동 여부는 Graph LLM 입력에 글로만 표시된다.</li>
<li><b>완료 상태는 LLM의 판단이다.</b> 코드는 id와 연결 관계만 확인하고, 상태의 의미(“물병”과 “물잔”이 같은 상태인지)는 확인하지 않는다.</li>
<li><b>문장과 필드가 다를 수 있다.</b> 예: 문장은 “in the bedroom”인데 <code>room</code> 필드가 비어 있는 경우.</li>
</ul>
</section>

<section class="pb">
<h2>부록 A. 파일과 함수 지도</h2>
{table(["파일", "주요 함수 / 상수", "역할"], [
    ["core.py", "TaskConfig, AgentInput, Offer, Node, Plan, Edge, DURATION_MIN, MAIN_ROOM_MEANING", "데이터 모델, 공통 상수, main room 문장"],
    ["llm.py", "OpenAILLM, MockLLM, BaseLLM.complete", "LLM 호출, JSON 재시도, io_log 기록, MockLLM(오프라인 재현)"],
    ["stage1_offer.py", "CAPABILITY_VERBS, robot_verbs, team_verbs, make_offer", "Stage 1 프롬프트와 후처리"],
    ["stage2_local_plan.py", "PLAN_SYSTEM, tidy, make_local_plan", "Stage 2 프롬프트와 형식·물리 검사"],
    ["stage3_edge_proposal.py", "feasible_providers, check_source, add_provider_step, edge_proposal, draft_for_unanswered, center_candidates", "Stage 3 프롬프트, 답 검사, 후보 엣지, 코드 초안"],
    ["stage4_alignment.py", "PlanGraph.analyse / graph_text / apply_llm / _mixed_chains / apply_default / cleanup / schedule, graph_alignment", "Stage 4 전체"],
    ["render.py", "render, metrics, draw", "계획 문장, 리포트, 지표, 그림"],
    ["pipeline.py", "run_pipeline", "4단계 연결, ablation 설정, 결과 저장"],
    ["experiment/loader.py", "load_all, build_cda_task_config, get_image_paths", "데이터 읽기, main room, 이미지 매칭"],
    ["experiment/run_cda1129.py", "—", "실험 실행 (결과: results/final/run{{N}} 또는 testing)"],
], cls="small")}
<h2>부록 B. 실행 방법</h2>
<p><code>experiment</code> 폴더에서 실행한다. 이미지는 기본으로 <code>image/downscale/</code>을 쓴다 (API 비용 절감).</p>
{pre("python run_cda1129.py --task task3_abstract --n-robots 4 --testing")}
<p><code>--testing</code>은 <code>results/final/testing/</code>에 덮어쓰고, 없으면 <code>results/final/run{{N}}</code>에 번호를 붙여 저장한다.
<code>--n-robots</code>는 2, 4, 6 중 하나다. 저장되는 <code>ours_cda_io_log.json</code>에는 모든 LLM 입력과 출력이 있어,
이 문서의 예시처럼 MockLLM으로 API 없이 다시 처리할 수 있다.</p>
</section>
</body></html>"""

out_html = os.path.join(HERE, "CDA-1129_methodology.html")
open(out_html, "w", encoding="utf-8").write(doc)
print("html:", out_html)

edge = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
out_pdf = os.path.join(HERE, "CDA-1129_methodology.pdf")
url = "file:///" + out_html.replace("\\", "/")
subprocess.run([edge, "--headless", "--disable-gpu", "--no-pdf-header-footer", "--print-to-pdf-no-header",
                f"--print-to-pdf={out_pdf}", url], check=False, timeout=120,
               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
print("pdf:", out_pdf, os.path.exists(out_pdf) and os.path.getsize(out_pdf))
