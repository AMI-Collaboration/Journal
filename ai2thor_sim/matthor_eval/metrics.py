"""Metrics of SMART-LLM / LaMMA-P. Two modes that are never mixed in one result file.

original_code     line-by-line ports of the public evaluation code. SMART-LLM and LaMMA-P ship the
                  SAME data/aithor_connect/end_thread.py and aithor_connect.py (diff is empty at the
                  commits in official_data/SOURCE.json), so there is one "original code".
paper_definition  what the papers' text says (SMART-LLM Sec. V-D, LaMMA-P Sec. V-B).

Every function says where its logic comes from. Anything the sources do not pin down is named
*_reconstructed and never reported under the papers' metric name.
"""

MODES = ("original_code", "paper_definition")


def _temperature(obj):
    # ai2thor >= 3 calls the key "temperature" (what end_thread.py reads); 2.x calls it "ObjectTemperature".
    return obj.get("temperature", obj.get("ObjectTemperature"))


# ------------------------------------------------------------------ transitions (original code)
def append_trans_ctr(allocated_plan):
    """Port of scripts/execute_plan.py:6-15 (identical in both repositories).

    Counts the blank-line separated segments of code_plan.py that are neither a function definition,
    nor a thread creation, nor a join, and end with ")". The value becomes `no_trans`.
    Only difference: the original indexes cd[-1] and raises IndexError on an empty segment; here an
    empty segment is skipped (an empty plan gives 0).
    """
    brk_ctr = 0
    code_segs = allocated_plan.split("\n\n")
    for cd in code_segs:
        if not cd:
            continue
        if "def" not in cd and "threading.Thread" not in cd and "join" not in cd and cd[-1] == ")":
            brk_ctr += 1
    return brk_ctr


# ------------------------------------------------------------------ GCR
def gcr_original(objs, ground_truth):
    """Port of data/aithor_connect/end_thread.py:17-77.

    objs = metadata["objects"] after execution, ground_truth = the record's object_states.
    Kept on purpose, because this is what the public code does:
      * names are matched by substring (obj_name in obj["name"]; rec in receptacleObjectId)
      * every matching object adds 1, so gcr_complete can exceed gcr_tasks and GCR can exceed 1
      * the denominator is the number of object_states entries, not the number of conditions
      * states other than SLICED OFF ON HOT COOKED OPENED CLOSED PICKED are never satisfied
        (the dataset also has BROKEN, EMPTY, "Sliced", "None")
      * no entries at all gives GCR = 1
    """
    gcr_tasks = 0.0
    gcr_complete = 0.0
    per_goal = []
    for obj_gt in ground_truth:
        obj_name = obj_gt['name']
        state = obj_gt['state']
        contains = obj_gt['contains']
        gcr_tasks += 1
        before = gcr_complete
        hits = []
        for obj in objs:
            if state == 'SLICED':
                if obj_name in obj["name"] and obj["isSliced"]:
                    gcr_complete += 1
                    hits.append(obj["name"])
            if state == 'OFF':
                if obj_name in obj["name"] and not obj["isToggled"]:
                    gcr_complete += 1
                    hits.append(obj["name"])
            if state == 'ON':
                if obj_name in obj["name"] and obj["isToggled"]:
                    gcr_complete += 1
                    hits.append(obj["name"])
            if state == 'HOT':
                if obj_name in obj["name"] and _temperature(obj) == 'Hot':
                    gcr_complete += 1
                    hits.append(obj["name"])
            if state == 'COOKED':
                if obj_name in obj["name"] and obj["isCooked"]:
                    gcr_complete += 1
                    hits.append(obj["name"])
            if state == 'OPENED':
                if obj_name in obj["name"] and obj["isOpen"]:
                    gcr_complete += 1
                    hits.append(obj["name"])
            if state == 'CLOSED':
                if obj_name in obj["name"] and not obj["isOpen"]:
                    gcr_complete += 1
                    hits.append(obj["name"])
            if state == 'PICKED':
                if obj_name in obj["name"] and obj["isPickedUp"]:
                    gcr_complete += 1
                    hits.append(obj["name"])
            if len(contains) != 0 and obj_name in obj["name"]:
                for rec in contains:
                    if obj['receptacleObjectIds'] is not None:
                        for r in obj['receptacleObjectIds']:
                            if rec in r:
                                gcr_complete += 1
                                hits.append(f'{obj["name"]} contains {r}')
        per_goal.append({"goal": obj_gt, "count": gcr_complete - before, "hits": hits})
    gcr = 1 if gcr_tasks == 0 else gcr_complete / gcr_tasks
    return {"GCR": gcr, "total_goal_conditions": gcr_tasks, "satisfied_goal_conditions": gcr_complete,
            "per_goal": per_goal,
            "unsatisfied_goals": [g["goal"] for g in per_goal if g["count"] == 0]}


_STATE_TESTS = {  # paper mode; first eight are the table of end_thread.py, the rest are flagged extensions
    "SLICED": lambda o: bool(o.get("isSliced")),
    "OFF": lambda o: not o.get("isToggled"),
    "ON": lambda o: bool(o.get("isToggled")),
    "HOT": lambda o: _temperature(o) == "Hot",
    "COOKED": lambda o: bool(o.get("isCooked")),
    "OPENED": lambda o: bool(o.get("isOpen")),
    "CLOSED": lambda o: not o.get("isOpen"),
    "PICKED": lambda o: bool(o.get("isPickedUp")),
    "BROKEN": lambda o: bool(o.get("isBroken")),
    "EMPTY": lambda o: not (o.get("receptacleObjectIds") or []),
}
PAPER_STATE_EXTENSIONS = ("BROKEN", "EMPTY")   # in the dataset, absent from the public code


def _type_of(obj):
    return obj.get("objectType") or obj["objectId"].split("|")[0]


def gcr_paper(objs, ground_truth):
    """SMART-LLM V-D / LaMMA-P V-B: "the set difference between the ground truth final state and the
    achieved final state, normalized by the number of task-specific goals".

    A goal condition is one required state of one object, or one required (receptacle contains item)
    pair. A condition counts once, however many objects satisfy it; GCR = satisfied / total, in [0, 1].
    Names are compared with the AI2-THOR object type, ignoring case and surrounding blanks (the
    dataset has "CellPhone ", "cabinet", "lettuce"). Assumptions beyond the papers' sentence:
      * the state value is compared ignoring case; "None" / None means no state condition
      * BROKEN -> isBroken and EMPTY -> no contained object are added (PAPER_STATE_EXTENSIONS)
      * a state no object can show (e.g. "Sliced" on a Fridge) or an unknown value stays a condition
        and is reported unsatisfied; it is not dropped
    """
    conditions = []
    for g in ground_truth:
        name = str(g.get("name", "")).strip().casefold()
        named = [o for o in objs if _type_of(o).casefold() == name]
        state = g.get("state")
        if state not in (None, "None", ""):
            key = str(state).strip().upper()
            test = _STATE_TESTS.get(key)
            ok = bool(test) and any(test(o) for o in named)
            conditions.append({"object": g.get("name"), "state": state, "satisfied": ok,
                               "known_state": bool(test), "extension": key in PAPER_STATE_EXTENSIONS})
        for item in g.get("contains") or []:
            want = str(item).strip().casefold()
            ok = any(str(r).split("|")[0].casefold() == want or
                     str(r).split("|")[-1].casefold().startswith(want)     # slices: ...|LettuceSliced_1
                     for o in named for r in (o.get("receptacleObjectIds") or []))
            conditions.append({"object": g.get("name"), "contains": item, "satisfied": ok})
    total = len(conditions)
    sat = sum(c["satisfied"] for c in conditions)
    return {"GCR": (sat / total) if total else None,
            "GCR_null_reason": None if total else "the record has no goal condition",
            "total_goal_conditions": total, "satisfied_goal_conditions": sat, "per_goal": conditions,
            "unsatisfied_goals": [c for c in conditions if not c["satisfied"]]}


# ------------------------------------------------------------------ Exe
def exe_original(trace):
    """aithor_connect.py:43-181. total_exec += 1 for PickupObject PutObject ToggleObjectOn
    ToggleObjectOff OpenObject CloseObject SliceObject ThrowObject BreakObject, each sent with
    forceAction=True; success_exec += 1 when metadata['errorMessage'] == "". Navigation
    (ObjectNavExpertAction, MoveAhead, MoveBack, Rotate*), Done, and CleanObject (queued by the
    skill, but the executor has no branch for it) are not counted. end_thread.py:12 divides without
    a guard, so a plan with no counted action raises ZeroDivisionError there: Exe is None here.
    """
    counted = [a for a in trace if a.get("counted")]
    ok = [a for a in counted if a.get("success")]
    return {"Exe": (len(ok) / len(counted)) if counted else None,
            "Exe_null_reason": None if counted else
            "no counted action (the original code raises ZeroDivisionError at end_thread.py:12)",
            "attempted_actions": len(counted), "successful_actions": len(ok),
            "failed_actions": [a for a in counted if not a.get("success")]}


def exe_paper(trace, plan_steps):
    """"Exe is the fraction of actions in the task plan that can be executed" (SMART-LLM V-D).

    Denominator = every action of the plan: the simulator actions the original executor counts, plus
    plan steps the official skill set cannot express or that the official executor silently skips
    (CleanObject); those count as not executed. Messages between robots ("Ask R2 to ...") are not
    actions and are left out. Navigation steps are left out, as in the original code. This reading
    of "actions in the task plan" is ours; the papers give no formula.
    """
    counted = [a for a in trace if a.get("counted")]
    ok = [a for a in counted if a.get("success")]
    extra = [s for s in plan_steps if s["kind"] in ("unsupported", "official_noop")]
    total = len(counted) + len(extra)
    return {"Exe": (len(ok) / total) if total else None,
            "Exe_null_reason": None if total else "the plan has no action",
            "attempted_actions": total, "successful_actions": len(ok),
            "failed_actions": [a for a in counted if not a.get("success")] +
                              [{"plan_step": s["text"], "robot": s["robot"], "t": s["t"],
                                "error": "not executable with the official skills: " + s["why"]} for s in extra]}


# ------------------------------------------------------------------ RU / SR
def ru_original(no_trans, trans_gt, max_trans):
    """Port of end_thread.py:82-90 (note the +1 on both dataset values)."""
    if no_trans is None or trans_gt is None or max_trans is None:
        missing = [n for n, v in (("no_trans", no_trans), ("trans", trans_gt), ("max_trans", max_trans)) if v is None]
        return None, "not computable: " + ", ".join(missing) + " missing (the official record has no such value)"
    max_trans = max_trans + 1
    no_trans_gt = trans_gt + 1
    if max_trans == no_trans_gt and no_trans_gt == no_trans:
        ru = 1
    elif max_trans == no_trans_gt:
        ru = 0
    else:
        ru = (max_trans - no_trans) / (max_trans - no_trans_gt)
    return ru, None


LAMMA_P_EXECUTE_PLAN_DEFAULTS = {"no_trans_gt": 0, "max_trans": 10, "floor_no": 1}


def ru_lamma_p_public_defaults(no_trans):
    """What the PUBLIC LaMMA-P scripts/execute_plan.py would print: it does not read the dataset and
    hard-codes no_trans_gt = 0, max_trans = 10 (and floor_no = 1) at lines 43, 59, 60. Reported as a
    diagnostic only, never as RU."""
    ru, _ = ru_original(no_trans, LAMMA_P_EXECUTE_PLAN_DEFAULTS["no_trans_gt"], LAMMA_P_EXECUTE_PLAN_DEFAULTS["max_trans"])
    return ru


def success(gcr, ru):
    """TCR and the two SR definitions for one task.
    end_thread.py:79-93: tc = 1 if gcr == 1.0; sr = 1 if tc == 1 and ru == 1   (= SMART-LLM V-D)
    LaMMA-P V-B: "successful execution occurs when all task-specific goals are achieved"  -> GCR == 1
    """
    if gcr is None:
        return {"TCR": None, "SR_SMART_LLM": None, "SR_LAMMA_P": None}
    tc = int(gcr == 1.0)
    # tc == 0 gives sr == 0 whatever RU is, so SR_SMART_LLM is only unknown when tc == 1 and RU is not computable
    sr = 0 if tc == 0 else (None if ru is None else int(ru == 1))
    return {"TCR": tc, "SR_SMART_LLM": sr, "SR_LAMMA_P": tc}


# ------------------------------------------------------------------ Eff (not in the public code)
def eff_reconstructed(gt_steps, actual_steps):
    """LaMMA-P V-B: "Eff captures system efficiency as the ratio between the total action time steps
    and the ground truth time steps. Both RU and Eff are assessed only on successful executions."

    No public script computes Eff (scripts/count_actions.py only counts parenthesis pairs in
    combined_plan.py). Reconstruction, reported as Eff_reconstructed:
        per task   gt_steps / actual_steps
        dataset    sum(gt_steps) / sum(actual_steps) over successful executions (see evaluate.py)
    Assumptions: ground truth time steps = the record's "min_trans"; action time steps = number of
    skill calls of the plan as written (the count_actions.py idea: one call = one "(...)" pair);
    the ratio is taken ground truth / actual because Table I marks Eff as higher-is-better.
    """
    if gt_steps is None:
        return None, 'the official record has no "min_trans"'
    if not actual_steps:
        return None, "the plan has no action"
    return gt_steps / actual_steps, None
