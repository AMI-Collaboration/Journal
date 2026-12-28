"""Plan-to-AI2-THOR adapter: the project's Joint Plan text -> official skill calls.

One code path for every method (ours_cda, baselines, ablations): the input is always the
"### Joint Plan" text of the result file (experiment/joint_plan_format.py), so no method gets a
private translation.

The adapter only TRANSLATES. It never repairs a plan: no step is added, dropped, reordered or
retargeted, a step the official skill set cannot express stays in the plan as "unsupported", and a
name that is not an object of the scene stays unresolved (the action then fails in the executor).
No LLM is used; the verb table and the object lexicon below are fixed and the same for all methods.

Official skills (resources/actions.py, data/aithor_connect/aithor_connect.py):
  GoToObject PickupObject PutObject SwitchOn SwitchOff OpenObject CloseObject SliceObject
  BreakObject ThrowObject CleanObject
(DropHandObject, PushObject, PullObject are listed in actions.py but have no implementation in
aithor_connect.py, so they are not targets here.)
"""
import re

# ------------------------------------------------------------------ joint plan text -> steps
_T = re.compile(r"^\s*\[t\s*=\s*(\d+)\]\s*$")
_LINE = re.compile(r"^\s*-\s*(R\d+)\s*(?:\[(\w+)\])?\s*:?\s*(.+?)\s*$")


def parse_joint_plan(text):
    """-> [{"t", "robot", "agent", "tag", "text", "line"}] in the order of the text."""
    steps, t = [], None
    body = (text or "").split("### Provenance")[0]
    for n, line in enumerate(body.splitlines()):
        m = _T.match(line)
        if m:
            t = int(m.group(1))
            continue
        m = _LINE.match(line)
        if m and t is not None:
            steps.append({"t": t, "robot": m.group(1), "agent": int(m.group(1)[1:]) - 1,
                          "tag": m.group(2), "text": m.group(3), "line": n})
    return steps


# ------------------------------------------------------------------ sentence -> skill template
_PREP = r"(?:in front of|next to|inside of|inside|into|onto|from|under|near|in|on|at|to)"
_VERBS = [  # (regex on the start of the sentence, skill template)
    (r"(?:ask|tell|request)\s+R\d+\b", "COMMUNICATION"),
    (r"(?:go|move|navigate|walk)\s+to\b", "GoToObject"),
    (r"(?:pick\s*up|take|grab|get)\b", "PickupObject"),
    (r"(?:put\s+down|put|place|store|insert|set\s+down|set|drop)\b", "PutObject"),
    (r"(?:bring|move|carry|transport)\b", "TRANSPORT"),
    (r"throw(?:\s+away)?\b", "ThrowObject"),
    (r"(?:slice|cut|chop)\b", "SliceObject"),
    (r"(?:break|smash)\b", "BreakObject"),
    (r"open\b", "OpenObject"),
    (r"close\b", "CloseObject"),
    (r"(?:switch|turn)\s+on\b", "SwitchOn"),
    (r"(?:switch|turn)\s+off\b", "SwitchOff"),
    (r"(?:wash|clean|rinse)\b", "CleanObject"),
    (r"(?:give|hand|pass|receive)\b", "HANDOVER"),
]
_VERBS = [(re.compile("^" + p, re.I), s) for p, s in _VERBS]


# A durative action written as two lines ("Start slicing the potato." ... "Finish slicing the potato."),
# as the PDDL-to-joint-plan conversion of LaMMA-P writes it: the Start line is the action, the Finish
# line only marks its end. The -ing form is read as the verb itself (same skill, nothing added).
_DURATIVE = re.compile(r"^(start|begin|finish|end|complete)(?:s|ing)?\s+(?=\w+ing\b)", re.I)
_GERUND = {
    "going": "go", "moving": "move", "navigating": "navigate", "walking": "walk",
    "picking": "pick", "taking": "take", "grabbing": "grab", "getting": "get",
    "putting": "put", "placing": "place", "storing": "store", "inserting": "insert", "setting": "set",
    "dropping": "drop", "bringing": "bring", "carrying": "carry", "transporting": "transport",
    "throwing": "throw", "slicing": "slice", "cutting": "cut", "chopping": "chop",
    "breaking": "break", "smashing": "smash", "opening": "open", "closing": "close",
    "switching": "switch", "turning": "turn", "washing": "wash", "cleaning": "clean", "rinsing": "rinse",
    "giving": "give", "handing": "hand", "passing": "pass", "receiving": "receive",
    "asking": "ask", "telling": "tell", "requesting": "request",
}
NO_ACTION = ("communication", "end_marker")       # step kinds that are not actions of the plan


def durative(sentence):
    """-> (phase, sentence with the plain verb). phase: "start" | "end" | None (not a durative line)."""
    s = sentence.strip()
    m = _DURATIVE.match(s)
    if not m:
        return None, sentence
    phase = "start" if m.group(1).lower() in ("start", "begin") else "end"
    rest = s[m.end():]
    word = rest.split(None, 1)[0]
    base = _GERUND.get(word.lower())
    return phase, (base + rest[len(word):]) if base else rest


def _strip_np(s):
    s = re.sub(r"[\[\]\.]", " ", s).strip()
    s = re.sub(r"^(?:the|a|an|some|all(?: the)?)\s+", "", s, flags=re.I)
    return re.sub(r"\s+", " ", s).strip()


def parse_sentence(sentence):
    """-> (template, object phrases, receptacle phrase or None)."""
    s = sentence.strip().rstrip(".").strip()
    s = re.sub(r"\s+for\s+R\d+\b", "", s)                       # "... for R1": who is helped, not an object
    s = re.sub(r"\s+(?:with|using)\s+(?:the|a|an)\s+[\w ]+$", "", s, flags=re.I)   # "... with the knife": the tool, not the target
    for rx, skill in _VERBS:
        m = rx.match(s)
        if not m:
            continue
        rest = s[m.end():].strip()
        parts = re.split(rf"\s+{_PREP}\s+", " " + rest, maxsplit=1, flags=re.I)
        objs = [_strip_np(x) for x in re.split(r",|\band\b", parts[0]) if _strip_np(x)]
        recp = _strip_np(parts[1]) if len(parts) > 1 else None
        if skill == "GoToObject":                                 # "go to the X": X is the whole rest
            objs, recp = [_strip_np(rest)], None
        return skill, objs, recp
    return "UNKNOWN", [], None


# ------------------------------------------------------------------ object lexicon (fixed)
SYNONYMS = {  # normalised phrase -> candidate AI2-THOR types, first one present in the scene wins
    "light": ["LightSwitch"], "lights": ["LightSwitch"], "lamp": ["FloorLamp", "DeskLamp"],
    "trash": ["GarbageCan"], "trashcan": ["GarbageCan"], "trashbin": ["GarbageCan"], "garbage": ["GarbageCan"],
    "bin": ["GarbageCan"], "dustbin": ["GarbageCan"], "wastebasket": ["GarbageCan"],
    "tv": ["Television"], "counter": ["CounterTop"], "kitchencounter": ["CounterTop"],
    "phone": ["CellPhone"], "mobilephone": ["CellPhone"], "mobile": ["CellPhone"], "smartphone": ["CellPhone"],
    "stove": ["StoveBurner"], "burner": ["StoveBurner"], "tap": ["Faucet"], "sinkfaucet": ["Faucet"],
    "refrigerator": ["Fridge"], "coffeemaker": ["CoffeeMachine"], "computer": ["Laptop"],
    "bat": ["BaseballBat"], "racket": ["TennisRacket"], "tennisracquet": ["TennisRacket"],
    "keys": ["KeyChain"], "key": ["KeyChain"], "remote": ["RemoteControl"], "couch": ["Sofa"],
    "table": ["DiningTable", "CoffeeTable", "SideTable"], "cupboard": ["Cabinet"],
    "blind": ["Blinds"], "tissue": ["ToiletPaper"], "soap": ["SoapBar"], "barofsoap": ["SoapBar"],
    "sponge": ["DishSponge"], "breadloaf": ["Bread"], "loafofbread": ["Bread"], "wateringcan": ["WateringCan"],
    "nightstand": ["SideTable"], "bedsidetable": ["SideTable"],
}
TOGGLE_SYNONYMS = {"stove": ["StoveKnob"], "burner": ["StoveKnob"]}   # what a robot switches on a stove


def _key(phrase):
    return re.sub(r"[^a-z0-9]", "", (phrase or "").lower())


def resolve(phrase, scene_types, skill=None):
    """Phrase of the plan -> AI2-THOR object type of this scene, or None. Deterministic, no LLM."""
    k = _key(phrase)
    if not k:
        return None
    low = {t.lower(): t for t in scene_types}
    for cand in (k, k[:-1] if k.endswith("s") else None, k[:-2] if k.endswith("es") else None):
        if cand and cand in low:
            return low[cand]
    if k.endswith("location") and len(k) > 8:        # "the apple location" = where the apple is
        return resolve(k[:-8], scene_types, skill)
    table = dict(SYNONYMS)
    if skill in ("SwitchOn", "SwitchOff"):
        table.update(TOGGLE_SYNONYMS)
    for cand in (k, k[:-1] if k.endswith("s") else None):
        for t in table.get(cand, []) if cand else []:
            if t in scene_types:
                return t
    # adjective + noun ("washed lettuce", "red book", "sliced potato"): longest type the phrase ends with
    ends = sorted((t for t in low if k.endswith(t)), key=len, reverse=True)
    if ends:
        return low[ends[0]]
    for syn in sorted(table, key=len, reverse=True):
        if k.endswith(syn):
            for t in table[syn]:
                if t in scene_types:
                    return t
    return None


# ------------------------------------------------------------------ steps -> skill calls
def build(joint_plan_text, scene_types):
    """Joint plan text + object types of the scene -> plan dict used by the executor and the metrics.

    step["kind"]: interaction | navigation | official_noop | unsupported | communication | end_marker
    step["calls"]: [{"skill", "args", "phrases", "unresolved"}]  (official skill calls, in order)

    Fixed translation rules that are not one-to-one:
      * "Put/Place/Store X and Y on Z"   -> one PutObject per object, in the order written
      * "Bring/Move/Carry X to Y"        -> PickupObject(X) + PutObject(X, Y) when the plan has no
        earlier step in which this robot picked X up and has not put it down since; otherwise only
        PutObject(X, Y). Decided from the plan text alone, never from the simulator state.
      * "Wash/Clean X"                   -> CleanObject(X): an official skill, which the official
        executor queues and then ignores (no simulator action, not counted in Exe).
      * give / receive between robots, and any other verb -> unsupported (no official skill)
      * "Ask R2 to ..."                  -> communication (a message, not an action)
      * "Start slicing X" / "Finish slicing X" -> the Start line is read as "Slice X"; the Finish line
        is an end marker (no action, not counted). Same for every -ing verb in _GERUND.
      * "... with the knife" (tool) is dropped: official skills take the target only
      * "the X location" is read as X
    """
    steps = parse_joint_plan(joint_plan_text)
    holding = {}                                   # robot -> set of object keys picked up in the plan text
    for s in sorted(steps, key=lambda x: (x["t"], x["line"])):
        phase, sentence = durative(s["text"])
        template, objs, recp = parse_sentence(sentence)
        s.update(template=template, calls=[], why=None)
        held = holding.setdefault(s["robot"], set())

        def call(skill, *phrases):
            types = [resolve(p, scene_types, skill) for p in phrases]
            s["calls"].append({"skill": skill, "phrases": list(phrases),
                               "args": [t if t else (p or "") for t, p in zip(types, phrases)],
                               "unresolved": [p for t, p in zip(types, phrases) if not t]})
            return types

        def okey(p):
            return resolve(p, scene_types) or _key(p)

        if phase == "end":
            s["kind"], s["why"] = "end_marker", "end of a durative action (the action is its Start line)"
        elif template == "COMMUNICATION":
            s["kind"], s["why"] = "communication", "message to another robot"
        elif template in ("HANDOVER", "UNKNOWN"):
            s["kind"] = "unsupported"
            s["why"] = ("hand-over between robots has no official skill" if template == "HANDOVER"
                        else "verb has no official skill")
        elif not objs:
            s["kind"], s["why"] = "unsupported", "no object in the sentence"
        elif template == "GoToObject":
            s["kind"] = "navigation"
            call("GoToObject", objs[0])
        elif template == "CleanObject":
            s["kind"], s["why"] = "official_noop", "CleanObject is queued but never executed by aithor_connect.py"
            for o in objs:
                call("CleanObject", o)
        elif template == "PickupObject":
            s["kind"] = "interaction"
            for o in objs:
                call("PickupObject", o)
                held.add(okey(o))
        elif template == "PutObject":
            s["kind"] = "interaction"
            for o in objs:
                call("PutObject", o, recp)
                held.discard(okey(o))
        elif template == "TRANSPORT":
            s["kind"] = "interaction"
            for o in objs:
                if okey(o) not in held:
                    call("PickupObject", o)
                call("PutObject", o, recp)
                held.discard(okey(o))
        else:                                       # one-object skills
            s["kind"] = "interaction"
            for o in objs:
                call(template, o)
    plan = {"steps": steps}
    plan.update(structure(steps))
    plan["code_plan"] = code_plan(plan)
    acting = [s for s in steps if s["kind"] not in NO_ACTION]
    plan["action_steps"] = sum(max(1, len(s["calls"])) for s in acting)
    plan["makespan"] = (max(s["t"] for s in steps) + 1) if steps else 0
    return plan


# ------------------------------------------------------------------ parallel / sequential structure
def structure(steps):
    """Blocks and stages, read off the time steps of the joint plan (nothing is rescheduled).

    block  a run of consecutive time steps of ONE robot (a robot that pauses for a time step or more
           starts a new block); it becomes one sub-task function of the code plan
    stage  blocks whose time spans overlap (they run in parallel); a new stage starts only when every
           block of the previous one has ended. This is the SMART-LLM notion "one group of robots
           completes their sub-tasks, allowing another group to take over" (Sec. V-A).
    Messages ("Ask R2 to ...") are not actions and do not make a robot active.
    """
    acting = sorted((s for s in steps if s["kind"] not in NO_ACTION), key=lambda x: (x["t"], x["line"]))
    blocks = []
    last = {}
    for s in acting:
        b = last.get(s["robot"])
        if b is None or s["t"] - b["end"] > 1:
            b = {"robot": s["robot"], "agent": s["agent"], "start": s["t"], "end": s["t"], "steps": []}
            blocks.append(b)
            last[s["robot"]] = b
        b["end"] = s["t"]
        b["steps"].append(s)
    blocks.sort(key=lambda b: (b["start"], b["agent"]))
    stages = []
    for i, b in enumerate(blocks, 1):
        b["name"] = f"subtask_{i}"
        if stages and b["start"] <= stages[-1]["end"]:
            stages[-1]["blocks"].append(b)
            stages[-1]["end"] = max(stages[-1]["end"], b["end"])
        else:
            stages.append({"start": b["start"], "end": b["end"], "blocks": [b]})
    return {"blocks": blocks, "stages": stages}


def _arg(a):
    return "'" + str(a).replace("\\", "").replace("'", "") + "'"


def code_plan(plan):
    """The plan in the format of the official code_plan.py (data/pythonic_plans/*_solution.py):
    one function per sub-task, threads for sub-tasks that run in parallel, a plain call for a
    sub-task that runs alone. scripts/execute_plan.py:append_trans_ctr() counts transitions on this
    text, so it is laid out exactly like the official examples (blank line between segments, none
    inside a function, no trailing newline)."""
    segs = []
    for b in plan["blocks"]:
        body = []
        for s in b["steps"]:
            body.append(f"    # t={s['t']}: {s['text']}")
            if not s["calls"]:
                body.append(f"    # no official skill ({s['why']})")
            for c in s["calls"]:
                body.append(f"    {c['skill']}(robot, {', '.join(_arg(a) for a in c['args'])})")
        if not any(not line.lstrip().startswith("#") for line in body):
            body.append("    pass")
        segs.append(f"def {b['name']}(robot):\n" + "\n".join(body))
    n = 0
    for st in plan["stages"]:
        if len(st["blocks"]) == 1:
            b = st["blocks"][0]
            segs.append(f"{b['name']}(robots[{b['agent']}])")
            continue
        names = []
        for b in st["blocks"]:
            n += 1
            names.append(f"task{n}_thread")
            segs.append(f"task{n}_thread = threading.Thread(target={b['name']}, args=(robots[{b['agent']}],))")
        segs[-len(names):] = ["\n".join(segs[-len(names):])]
        segs.append("\n".join(f"{x}.start()" for x in names))
        segs.append("\n".join(f"{x}.join()" for x in names))
    return "\n\n".join(segs)
