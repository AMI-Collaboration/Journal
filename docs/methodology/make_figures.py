"""Figures for the CDA-1129 methodology document (matplotlib only, no network).
Input: the stage dumps ex_task3.json / ex_task1.json made by replaying LLM outputs through the code."""
import json
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

HERE = os.path.dirname(os.path.abspath(__file__))
FIG = os.path.join(HERE, "fig")
os.makedirs(FIG, exist_ok=True)
DATA = sys.argv[1] if len(sys.argv) > 1 else HERE

for f in ("malgun.ttf", "malgunbd.ttf"):
    p = os.path.join(r"C:\Windows\Fonts", f)
    if os.path.exists(p):
        font_manager.fontManager.addfont(p)
plt.rcParams["font.family"] = "Malgun Gothic"
plt.rcParams["axes.unicode_minus"] = False

INK, MUTED, GRID = "#1f2933", "#6b7785", "#d9dee5"
C_LLM, C_CODE = "#2f6fb3", "#4a8a5a"
TYPE_COL = {"LOCAL": "#8a96a3", "ASK_HELP": "#d48a1f", "RECEIVE": "#c8553d", "HELP": "#2f6fb3", "PASS": "#3f8f5c"}


def box(ax, x, y, w, h, text, fc, ec, fs=9, color=INK, bold=False, ls="-"):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.06",
                                fc=fc, ec=ec, lw=1.2, ls=ls))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs, color=color,
            fontweight="bold" if bold else "normal", linespacing=1.35)


def arrow(ax, a, b, color=MUTED, lw=1.3, ls="-", rad=0.0, head=8, z=1):
    ax.add_patch(FancyArrowPatch(a, b, arrowstyle="-|>", mutation_scale=head, color=color, lw=lw, ls=ls,
                                 connectionstyle=f"arc3,rad={rad}", shrinkA=2, shrinkB=2, zorder=z))


# ---------------------------------------------------------------- 1. pipeline overview
def pipeline():
    fig, ax = plt.subplots(figsize=(10, 4.3))
    ax.set_xlim(0, 10); ax.set_ylim(0, 4.3); ax.axis("off")
    stages = [
        ("Stage 1\nOffer", "로봇별 병렬\n이미지 → 할 수 있는 일,\n필요한 일, 물건 목록", "LLM × N"),
        ("Stage 2\nLocal Plan", "로봇별 병렬\n자기 단계 계획\nLOCAL / RECEIVE / ASK_HELP", "LLM × N"),
        ("Stage 3\nEdge Proposal", "로봇별 병렬\n남의 요청에 답\nPASS / HELP → 후보 엣지", "LLM ≤ N"),
        ("Stage 4\nGraph Alignment", "중앙 1회\n상태·중복·연결 판단\n→ 규칙 검증·정리·스케줄", "LLM × 1"),
    ]
    x0, w, gap = 0.25, 2.1, 0.33
    for i, (name, body, calls) in enumerate(stages):
        x = x0 + i * (w + gap)
        box(ax, x, 2.35, w, 0.85, name, "#eef3f9", C_LLM, fs=10.5, bold=True)
        box(ax, x, 0.95, w, 1.2, body, "white", GRID, fs=8.6)
        ax.text(x + w / 2, 0.62, calls, ha="center", fontsize=8.6, color=C_LLM)
        if i < 3:
            arrow(ax, (x + w, 2.78), (x + w + gap, 2.78), color=INK, lw=1.6)
    ax.text(0.25, 3.75, "입력: task 문장 · deadline · main room · 로봇(방, 이동 여부, capability, 이미지, 숨은 물건)",
            fontsize=9, color=INK)
    ax.text(0.25, 0.2, "각 LLM 호출 뒤에는 코드 규칙이 형식·물리 조건을 검사한다 (LLM이 결정하고 규칙이 검증한다).  "
                       "단계 사이에는 barrier(모든 로봇이 끝나야 다음 단계).  최대 호출 수 = 3N + 1", fontsize=8.6, color=C_CODE)
    fig.savefig(os.path.join(FIG, "pipeline.png"), dpi=200, bbox_inches="tight")
    plt.close(fig)


# ---------------------------------------------------------------- 2. plan graph before / after
def plan_graph(d, name, title_before, title_after, highlight_note=None):
    nodes = d["graph"]["nodes"]
    order = d["graph"]["order"]
    robots = list(order)
    rooms = {r["id"]: r["room"].replace("_", " ") for r in d["robots"]}
    mob = {r["id"]: r["mobile"] for r in d["robots"]}
    pos = {}
    ncol = max(sum(nodes[i]["origin"] == "plan" for i in order[a]) for a in robots)
    for yi, a in enumerate(robots):
        own = [i for i in order[a] if nodes[i]["origin"] == "plan"]
        added = [i for i in order[a] if nodes[i]["origin"] != "plan"]
        for xi, nid in enumerate(own):
            pos[nid] = (1.6 + xi * 2.15, len(robots) - 1 - yi)
        for k, nid in enumerate(added):       # Stage 3 answers: one column on the right
            pos[nid] = (1.6 + (ncol + k) * 2.15 + 0.3, len(robots) - 1 - yi)
    cands = [c["edge"] for c in d["graph"]["candidates"]]
    links = {c["edge"] for c in d["graph"]["links"]}

    def draw(ax, after):
        width = max(p[0] for p in pos.values()) + 1.0
        ax.axvline(1.6 + ncol * 2.15 - 0.8, color=GRID, lw=0.8, ls=":")
        ax.text(1.6 + ncol * 2.15 - 0.7, len(robots) - 0.35, "Stage 3에서 추가된 답 →", fontsize=7, color=MUTED)
        ax.set_xlim(-0.2, width); ax.set_ylim(-0.75, len(robots) - 0.25); ax.axis("off")
        for yi, a in enumerate(robots):
            y = len(robots) - 1 - yi
            ax.axhline(y - 0.5, color=GRID, lw=0.6)
            ax.text(0.0, y, f"{a}\n{rooms[a]}\n{'mobile' if mob[a] else 'FIXED'}", fontsize=7.6, va="center",
                    color=INK, fontweight="bold")
        # SEQ (own order) edges
        for a in robots:
            ids = order[a]
            for u, v in zip(ids, ids[1:]):
                if nodes[u]["origin"] == "plan" and nodes[v]["origin"] == "plan":
                    alive = nodes[u]["status"] == "active" and nodes[v]["status"] == "active"
                    if after and not alive:
                        continue
                    arrow(ax, (pos[u][0] + 0.85, pos[u][1]), (pos[v][0] - 0.85, pos[v][1]), color="#b8c1cc", lw=1)
        for e in cands:
            s, t = e.split("->")
            if after and e not in links:
                continue
            col = C_LLM if after else "#d48a1f"
            (sx, sy), (tx, ty) = pos[s], pos[t]
            # answer -> request: leave the answer box on its left side, reach the request on its right side
            start = (sx - 0.85, sy) if sx > tx else (sx + 0.85, sy)
            end = (tx + 0.85, ty) if sx > tx else (tx - 0.85, ty)
            arrow(ax, start, end, color=col, lw=2.0 if after else 1.2, ls="-" if after else (0, (4, 2)),
                  rad=0.0 if sy == ty else (0.18 if sy < ty else -0.18), z=5, head=10)
        for nid, (x, y) in pos.items():
            n = nodes[nid]
            dead = n["status"] != "active"
            if after and dead:
                fc, ec, tc = "#f3f4f6", "#cfd5dc", "#9aa4ae"
            else:
                fc, ec, tc = "white", TYPE_COL[n["type"]], INK
            ls = (0, (3, 2)) if n["origin"] != "plan" else "-"
            label = n["text"].replace("_", " ")
            if len(label) > 30:
                label = label[:28] + "…"
            words, lines, cur = label.split(), [], ""
            for w in words:
                if len(cur) + len(w) > 16:
                    lines.append(cur); cur = w
                else:
                    cur = (cur + " " + w).strip()
            lines.append(cur)
            txt = f"{nid} · {n['type']}\n" + "\n".join(lines[:3])
            box(ax, x - 0.85, y - 0.33, 1.7, 0.66, txt, fc, ec, fs=6.3, color=tc, ls=ls)
            if after and dead:
                ax.text(x + 0.78, y + 0.25, "×", fontsize=11, color="#c8553d", ha="center", va="center",
                        fontweight="bold")

    fig, axes = plt.subplots(2, 1, figsize=(10.5, 2.2 * len(robots) + 0.8))
    draw(axes[0], False); axes[0].set_title(title_before, fontsize=10, loc="left", color=INK)
    draw(axes[1], True); axes[1].set_title(title_after, fontsize=10, loc="left", color=INK)
    handles = [plt.Line2D([], [], color=TYPE_COL[t], lw=3, label=t) for t in TYPE_COL]
    handles += [plt.Line2D([], [], color="#d48a1f", lw=1.2, ls=(0, (4, 2)), label="후보 엣지 (Stage 3)"),
                plt.Line2D([], [], color=C_LLM, lw=1.8, label="확정 링크 (Stage 4)"),
                plt.Line2D([], [], color="#b8c1cc", lw=1, label="자기 순서 (SEQ)")]
    fig.legend(handles=handles, loc="lower center", ncol=8, fontsize=7.2, frameon=False)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(os.path.join(FIG, f"graph_{name}.png"), dpi=200, bbox_inches="tight")
    plt.close(fig)


# ---------------------------------------------------------------- 3. schedule (Gantt)
def gantt(d, name):
    nodes = d["graph"]["nodes"]
    robots = list(d["graph"]["order"])
    ms = max([n["t_end"] for n in nodes.values() if n["status"] == "active" and n.get("t_end") is not None] + [1])
    fig, ax = plt.subplots(figsize=(10, 0.55 * len(robots) + 1.0))
    for yi, a in enumerate(robots):
        y = len(robots) - 1 - yi
        for nid in d["graph"]["order"][a]:
            n = nodes[nid]
            if n["status"] != "active" or n.get("t_start") is None:
                continue
            s, e = n["t_start"], n["t_end"]
            if e - s < 1e-9:
                ax.plot([s], [y], marker="v", color=TYPE_COL[n["type"]], ms=8)
                ax.text(s + 0.03, y + 0.3, nid, fontsize=6.5, color=TYPE_COL[n["type"]])
                continue
            ax.barh(y, e - s, left=s, height=0.56, color=TYPE_COL[n["type"]], alpha=0.9, edgecolor="white")
            lab = n["text"].replace("_", " ")
            lab = lab if len(lab) < 34 else lab[:32] + "…"
            ax.text(s + 0.05, y, f"{nid}\n{lab}", va="center", fontsize=6.2, color="white")
    ax.set_yticks(range(len(robots)))
    ax.set_yticklabels([f"{a} ({next(r['room'] for r in d['robots'] if r['id'] == a).replace('_', ' ')})"
                        for a in reversed(robots)], fontsize=8)
    ax.set_xlim(0, max(ms, 1) + 0.2)
    ax.set_xticks(range(int(ms) + 1))
    ax.set_xlabel("시간 (분) — 단계당 1분, ASK_HELP 0분(▼), 이동 시간은 따로 세지 않음", fontsize=8)
    ax.grid(axis="x", color=GRID, lw=0.6)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    fig.tight_layout()
    fig.savefig(os.path.join(FIG, f"gantt_{name}.png"), dpi=200, bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    pipeline()
    t3 = json.load(open(os.path.join(DATA, "ex_task3.json"), encoding="utf-8"))
    t1 = json.load(open(os.path.join(DATA, "ex_task1.json"), encoding="utf-8"))
    plan_graph(t3, "task3", "Stage 4 입력: Stage 2 단계 + Stage 3 답(점선 테두리) + 후보 엣지(점선 화살표)",
               "Stage 4 결과: 확정 링크만 남고, drop·제거된 단계는 회색(×)")
    plan_graph(t1, "task1", "Stage 4 입력 (task1)", "Stage 4 결과 (task1)")
    gantt(t3, "task3")
    gantt(t1, "task1")
    print("figures in", FIG)
