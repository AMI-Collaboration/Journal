"""Tests that need no simulator: ground truth, metrics, adapter, and our port against the official code.

  python -m unittest discover -s tests -v
"""
import glob
import hashlib
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import adapter          # noqa: E402
import gt               # noqa: E402
import metrics as M     # noqa: E402
import official         # noqa: E402

KITCHEN = ["Apple", "Fridge", "LightSwitch", "Lettuce", "Knife", "CounterTop", "GarbageCan", "Mug",
           "CoffeeMachine", "Cabinet", "StoveKnob", "Potato", "Sink", "Faucet", "Plate", "Tomato", "Egg", "Microwave"]


def obj(name, otype=None, **kw):
    o = {"name": name, "objectType": otype or name.split("_")[0], "objectId": f"{otype or name.split('_')[0]}|0|0|0",
         "isSliced": False, "isToggled": False, "temperature": "RoomTemp", "isCooked": False, "isOpen": False,
         "isPickedUp": False, "isBroken": False, "receptacleObjectIds": None}
    o.update(kw)
    return o


def plan(*lines):
    """lines: (t, "R1", "sentence") -> joint plan text"""
    out, cur = ["### Joint Plan"], None
    for t, r, s in lines:
        if t != cur:
            out += ["", f"[t={t}]"]
            cur = t
        out.append(f"- {r}: {s}")
    return "\n".join(out)


GT_APPLE = [{"name": "Fridge", "contains": ["Apple"], "state": None}, {"name": "LightSwitch", "contains": [], "state": "OFF"}]


class GroundTruth(unittest.TestCase):                                   # test 1
    @classmethod
    def setUpClass(cls):
        cls.records, cls.mapping = gt.load()

    def test_vendored_files_are_the_official_bytes(self):
        src = json.load(open(os.path.join(gt.OFFICIAL_DIR, "SOURCE.json")))
        for repo, info in src["repos"].items():
            self.assertRegex(info["commit"], r"^[0-9a-f]{40}$")
            for rel, sha in info["files"].items():
                with open(os.path.join(gt.OFFICIAL_DIR, repo, rel), "rb") as f:
                    self.assertEqual(hashlib.sha256(f.read()).hexdigest(), sha, rel)

    def test_every_line_is_loaded_and_kept_verbatim(self):
        n = 0
        for repo in ("LaMMA-P", "SMART-LLM"):
            for p in glob.glob(os.path.join(gt.OFFICIAL_DIR, repo, "data", "final_test", "*.json")):
                for i, line in enumerate(open(p, encoding="utf-8").read().split("\n"), 1):
                    if line.strip():
                        n += 1
                        r = self.records[f"{repo}:{os.path.basename(p)}:{i}"]
                        self.assertEqual(r["raw_line"], line)
                        self.assertIsNotNone(r["record"], r["gt_id"])
        self.assertEqual(n, len(self.records))

    def test_values_are_not_changed(self):
        r = self.records["LaMMA-P:FloorPlan15pddl.json:1"]
        self.assertEqual(r["parser"], "python_literal")           # the line says None, not null
        self.assertEqual(r["record"], {"task": "Put apple in fridge and switch off the light", "robot list": [1, 2, 3],
                                       "object_states": [{"name": "Fridge", "contains": ["Apple"], "state": None},
                                                         {"name": "LightSwitch", "contains": [], "state": "OFF"}],
                                       "trans": 1, "min_trans": 8})
        self.assertEqual(r["floor_plan"], 15)
        self.assertEqual([x["name"] for x in r["robots"]], ["robot1", "robot2", "robot3"])
        self.assertIn("PickupObject", r["robots"][0]["skills"])
        # "None" (string) and "CellPhone " (trailing blank) stay as written
        self.assertEqual(self.records["LaMMA-P:FloorPlan15.json:1"]["record"]["object_states"][0]["state"], "None")
        self.assertEqual(self.records["LaMMA-P:FloorPlan303.json:2"]["record"]["object_states"][1]["name"], "CellPhone ")

    def test_missing_values_stay_missing(self):
        f = gt.gt_fields(self.records["LaMMA-P:FloorPlan21.json:5"]["record"])      # no trans / max_trans in the file
        self.assertIsNone(f["trans"]); self.assertIsNone(f["max_trans"]); self.assertIsNone(f["min_trans"])
        f = gt.gt_fields(self.records["LaMMA-P:FloorPlan15pddl.json:7"]["record"])  # key spelled min_tans
        self.assertEqual(f["min_trans"], 15); self.assertTrue(f["notes"])
        self.assertIn("min_tans", self.records["LaMMA-P:FloorPlan15pddl.json:7"]["record"])

    def test_malformed_lines_are_flagged(self):
        r = self.records["LaMMA-P:FloorPlan303.json:3"]
        self.assertTrue(r["parser"].startswith("bracket_repair"))
        self.assertEqual(r["record"]["object_states"][0], {"name": "CellPhone", "contains": [], "state": "BROKEN"})
        rec, parser, err = gt.parse_record("this is not a record")
        self.assertIsNone(rec); self.assertTrue(err)

    def test_mapping(self):
        self.assertEqual(len(self.mapping), 30)
        self.assertEqual({m["task_type"] for m in self.mapping.values()}, {"compound", "complex", "vague"})
        for m in self.mapping.values():
            if m["match"] == "exact":
                self.assertEqual(m["project_task"], m["official_task"])
            if m["match"] != "none":
                self.assertEqual(self.records[m["gt_id"]]["floor_plan"], m["project_floor_plan"])
                self.assertEqual(self.records[m["gt_id"]]["repo"], "LaMMA-P")
        self.assertEqual(self.mapping["mat_complex"]["match"], "near")     # "a egg" in the official file
        self.assertIsNone(self.mapping["mat_compound_3"]["max_trans"])      # pddl file: no max_trans anywhere


class Metrics(unittest.TestCase):
    def test_all_goals_met(self):                                         # test 3
        objs = [obj("Fridge_1", receptacleObjectIds=["Apple|1|1|1"]), obj("LightSwitch_1"), obj("Apple_1")]
        for f in (M.gcr_original, M.gcr_paper):
            g = f(objs, GT_APPLE)
            self.assertEqual(g["GCR"], 1.0); self.assertEqual(g["unsatisfied_goals"], [])
        self.assertEqual(M.success(1.0, 1), {"TCR": 1, "SR_SMART_LLM": 1, "SR_LAMMA_P": 1})
        self.assertEqual(M.success(1.0, 0.5), {"TCR": 1, "SR_SMART_LLM": 0, "SR_LAMMA_P": 1})   # the two SR differ
        self.assertEqual(M.success(1.0, None)["SR_SMART_LLM"], None)

    def test_some_goals_met(self):                                        # test 4
        objs = [obj("Fridge_1", receptacleObjectIds=[]), obj("LightSwitch_1"), obj("Apple_1")]
        for f in (M.gcr_original, M.gcr_paper):
            g = f(objs, GT_APPLE)
            self.assertEqual(g["GCR"], 0.5); self.assertEqual(len(g["unsatisfied_goals"]), 1)
        self.assertEqual(M.success(0.5, None), {"TCR": 0, "SR_SMART_LLM": 0, "SR_LAMMA_P": 0})

    def test_goal_needs_the_final_state_not_the_plan(self):
        objs = [obj("Fridge_1", receptacleObjectIds=[]), obj("LightSwitch_1", isToggled=True), obj("Apple_1")]
        self.assertEqual(M.gcr_original(objs, GT_APPLE)["GCR"], 0.0)
        self.assertEqual(M.gcr_paper(objs, GT_APPLE)["GCR"], 0.0)

    def test_several_objects_with_the_same_name(self):                    # test 9
        objs = [obj("Cabinet_1"), obj("Cabinet_2"), obj("Cabinet_3", isOpen=True)]
        gt_ = [{"name": "Cabinet", "contains": [], "state": "CLOSED"}]
        o = M.gcr_original(objs, gt_)
        self.assertEqual(o["satisfied_goal_conditions"], 2.0)             # the public code adds 1 per object
        self.assertEqual(o["GCR"], 2.0)
        self.assertEqual(M.success(o["GCR"], 1)["TCR"], 0)                # ... and then gcr == 1.0 is false
        self.assertEqual(M.gcr_paper(objs, gt_)["GCR"], 1.0)              # a condition counts once
        # substring matching of the public code: "Sink" also matches the object named SinkBasin_...
        objs = [obj("Sink_1", receptacleObjectIds=[]), obj("SinkBasin_1", "SinkBasin", receptacleObjectIds=["Fork|1|1|1"])]
        gt_ = [{"name": "Sink", "contains": ["Fork"], "state": "None"}]
        self.assertEqual(M.gcr_original(objs, gt_)["GCR"], 1.0)
        self.assertEqual(M.gcr_paper(objs, gt_)["GCR"], 0.0)

    def test_states_missing_from_the_public_code(self):
        objs = [obj("Vase_1", isBroken=True)]
        gt_ = [{"name": "Vase", "contains": [], "state": "BROKEN"}]
        self.assertEqual(M.gcr_original(objs, gt_)["GCR"], 0.0)           # end_thread.py has no BROKEN branch
        p = M.gcr_paper(objs, gt_)
        self.assertEqual(p["GCR"], 1.0); self.assertTrue(p["per_goal"][0]["extension"])
        p = M.gcr_paper([obj("Fridge_1")], [{"name": "Fridge", "contains": [], "state": "Sliced"}])
        self.assertEqual(p["GCR"], 0.0)                                   # kept as an unsatisfied condition

    def test_exe(self):                                                   # tests 5 and 8
        trace = [{"counted": True, "success": True}, {"counted": True, "success": False, "error": "x"},
                 {"counted": False, "success": True, "action": "GoToObject"}]
        x = M.exe_original(trace)
        self.assertEqual((x["Exe"], x["attempted_actions"], x["successful_actions"]), (0.5, 2, 1))
        steps = [{"kind": "unsupported", "text": "Give the mug to R2", "robot": "R1", "t": 0, "why": "w"},
                 {"kind": "communication", "text": "Ask R2", "robot": "R1", "t": 0, "why": "w"}]
        self.assertAlmostEqual(M.exe_paper(trace, steps)["Exe"], 1 / 3)
        empty = M.exe_original([])
        self.assertIsNone(empty["Exe"]); self.assertIn("ZeroDivisionError", empty["Exe_null_reason"])

    def test_ru_formula(self):
        self.assertEqual(M.ru_original(1, 0, 0)[0], 1)            # 1 stage, gt 0 transitions, max 0
        self.assertEqual(M.ru_original(2, 0, 0)[0], 0)
        self.assertEqual(M.ru_original(1, 0, 1)[0], 1.0)          # (2 - 1) / (2 - 1)
        self.assertEqual(M.ru_original(2, 0, 1)[0], 0.0)
        self.assertEqual(M.ru_original(2, 0, 2)[0], 0.5)
        ru, why = M.ru_original(2, 0, None)
        self.assertIsNone(ru); self.assertIn("max_trans", why)
        self.assertIsNone(M.eff_reconstructed(None, 5)[0])
        self.assertEqual(M.eff_reconstructed(8, 10)[0], 0.8)


@unittest.skipUnless(official.available(), "official clones not found (set MATTHOR_OFFICIAL_ROOT)")
class AgainstOfficialCode(unittest.TestCase):                             # test 10
    def test_both_repositories_ship_the_same_evaluation_code(self):
        for rel in ("data/aithor_connect/end_thread.py", "data/aithor_connect/aithor_connect.py"):
            a, b = (open(os.path.join(official.ROOT, r, rel), "rb").read() for r in official.REPOS)
            self.assertEqual(a, b, rel)

    def _cases(self):
        objs = [obj("Fridge_1", receptacleObjectIds=["Apple|1|1|1", "Apple|1|1|1|AppleSliced_1"]),
                obj("LightSwitch_1"), obj("LightSwitch_2", isToggled=True), obj("Apple_1", isSliced=True),
                obj("Mug_1", temperature="Hot"), obj("Potato_1", isCooked=True), obj("Cabinet_1"), obj("Cabinet_2", isOpen=True),
                obj("Book_1", isOpen=True), obj("Vase_1", isBroken=True, isPickedUp=True), obj("Drawer_1", receptacleObjectIds=[])]
        yield objs, GT_APPLE
        yield objs, []
        yield objs[1:], GT_APPLE
        _, mapping = gt.load()
        records, _ = gt.load()
        for r in records.values():                      # every official record with a well-formed goal list
            st = (r["record"] or {}).get("object_states")
            if isinstance(st, list) and all(isinstance(g, dict) and {"name", "state", "contains"} <= set(g) for g in st):
                yield objs, st

    def test_gcr_tc_ru_sr_equal_the_official_end_thread(self):
        n = 0
        for objs, gt_ in self._cases():
            for no_trans, trans, max_trans in ((1, 0, 0), (2, 0, 0), (1, 1, 1), (2, 1, 1), (3, 0, 2), (2, 0, 3)):
                for repo in official.REPOS:
                    ref = official.run_end_thread(objs, gt_, 3, 4, no_trans, trans, max_trans, repo)
                    g = M.gcr_original(objs, gt_)
                    ru, _ = M.ru_original(no_trans, trans, max_trans)
                    s = M.success(g["GCR"], ru)
                    self.assertAlmostEqual(ref["GCR"], g["GCR"]); self.assertAlmostEqual(ref["RU"], ru)
                    self.assertEqual(ref["TC"], s["TCR"]); self.assertEqual(ref["SR"], s["SR_SMART_LLM"])
                    self.assertEqual(ref["Exec"], 0.75)
                    n += 1
        self.assertGreater(n, 500)

    def test_saved_runs_equal_the_official_end_thread(self):
        """Every evaluated plan on disk: final simulator state + counters -> official script == our result."""
        files = glob.glob(os.path.join(gt.EXPERIMENT_DIR, "results", "final", "*", "*robot", "matthor", "*",
                                       "eval_matthor", "*.original_code.json"))
        checked = 0
        for p in files:
            r = json.load(open(p, encoding="utf-8"))
            d, m = r.get("details") or {}, r["metrics"]
            if not r["evaluable"] or m["Exe"] is None or m["RU"] is None or m["GCR"] is None:
                continue                                 # the official script cannot run these (division by zero / no value)
            run = json.load(open(p.replace(".original_code.json", ".trace.json"), encoding="utf-8"))
            rec = gt.load()[0][r["ground_truth"]["gt_id"]]["record"]
            ref = official.run_end_thread(run["final_objects"], rec["object_states"], d["successful_actions"],
                                          d["attempted_actions"], d["actual_transitions"],
                                          d["ground_truth_transitions"], d["max_transitions"])
            for ours, theirs in (("GCR", "GCR"), ("RU", "RU"), ("Exe", "Exec"), ("TCR", "TC"), ("SR_SMART_LLM", "SR")):
                self.assertAlmostEqual(m[ours], ref[theirs], msg=f"{p} {ours}")
            checked += 1
        print(f"  [{checked} saved runs compared with the official end_thread.py]", end=" ")

    def test_transition_counter_equals_the_official_function(self):
        texts = [plan((0, "R1", "Pick up the apple"), (1, "R1", "Put the apple in the fridge")),
                 plan((0, "R1", "Pick up the apple"), (0, "R2", "Switch off the light"), (2, "R3", "Open the fridge")),
                 plan((0, "R1", "Pick up the apple"), (2, "R1", "Slice the lettuce"), (4, "R2", "Give the mug to R1"))]
        examples = glob.glob(os.path.join(official.ROOT, "*", "data", "pythonic_plans", "*.py"))
        codes = [adapter.build(t, KITCHEN)["code_plan"] for t in texts] + [open(p, encoding="utf-8").read() for p in examples]
        self.assertGreater(len(examples), 3)
        for repo in official.REPOS:
            f = official_fn = official.official_append_trans_ctr(repo)
            for code in codes:
                try:
                    ref = official_fn(code)
                except IndexError:                       # the official function fails on an empty segment
                    continue
                self.assertEqual(M.append_trans_ctr(code), ref)
        self.assertEqual([M.append_trans_ctr(c) for c in codes[:3]], [1, 2, 3])


class Adapter(unittest.TestCase):
    def test_translation(self):
        p = adapter.build(plan((0, "R1", "Pick up the apple on the counter."), (1, "R1", "Put down the apple in the fridge."),
                               (2, "R1", "Switch off the light in the kitchen."), (2, "R2", "Go to the coffee machine."),
                               (3, "R2", "Turn on the coffee machine on the coffee machine.")), KITCHEN)
        calls = [(c["skill"], c["args"]) for s in p["steps"] for c in s["calls"]]
        self.assertEqual(calls, [("PickupObject", ["Apple"]), ("PutObject", ["Apple", "Fridge"]),
                                 ("SwitchOff", ["LightSwitch"]), ("GoToObject", ["CoffeeMachine"]),
                                 ("SwitchOn", ["CoffeeMachine"])])
        self.assertEqual(p["action_steps"], 5)

    def test_cda_tags_and_baseline_lines_are_read_the_same(self):
        a = adapter.build("### Joint Plan\n\n[t=0]\n- R2 [HELP] Pick up the apple for R1 in the kitchen.", KITCHEN)
        b = adapter.build("### Joint Plan\n\n[t=0]\n- R2: Pick up the apple.", KITCHEN)
        self.assertEqual(a["steps"][0]["calls"], b["steps"][0]["calls"])
        self.assertEqual(a["code_plan"].replace(" for R1 in the kitchen", ""), b["code_plan"])

    def test_parallel_and_sequential_plans_of_the_same_goal(self):       # test 6
        par = adapter.build(plan((0, "R1", "Slice the lettuce"), (0, "R2", "Switch off the light")), KITCHEN)
        seq = adapter.build(plan((0, "R1", "Slice the lettuce"), (1, "R2", "Switch off the light")), KITCHEN)
        calls = lambda p: sorted((s["robot"], c["skill"], tuple(c["args"])) for s in p["steps"] for c in s["calls"])
        self.assertEqual(calls(par), calls(seq))                          # same actions ...
        self.assertEqual(M.append_trans_ctr(par["code_plan"]), 1)         # ... one group of robots
        self.assertEqual(M.append_trans_ctr(seq["code_plan"]), 2)         # ... one group takes over from the other
        self.assertIn("threading.Thread", par["code_plan"]); self.assertNotIn("threading.Thread", seq["code_plan"])
        self.assertEqual(M.ru_original(1, 0, 1)[0], 1.0); self.assertEqual(M.ru_original(2, 0, 1)[0], 0.0)
        self.assertEqual([s["t"] for s in seq["steps"]], [0, 1])          # time steps are not rescheduled

    def test_unknown_object_is_not_replaced(self):                        # test 7
        p = adapter.build(plan((0, "R1", "Pick up the unicorn on the counter")), KITCHEN)
        c = p["steps"][0]["calls"][0]
        self.assertEqual((c["skill"], c["args"], c["unresolved"]), ("PickupObject", ["unicorn"], ["unicorn"]))

    def test_empty_plan(self):                                            # test 8
        for text in ("### Joint Plan", "", None):
            p = adapter.build(text, KITCHEN)
            self.assertEqual((p["steps"], p["code_plan"], p["action_steps"]), ([], "", 0))
            self.assertEqual(M.append_trans_ctr(p["code_plan"]), 0)

    def test_nothing_is_repaired_or_added(self):
        text = plan((0, "R1", "Put down the apple in the fridge."), (1, "R1", "Give the mug to R2."),
                    (1, "R2", "Receive the mug from R1."), (2, "R1", "Ask R2 to boil the potato."),
                    (3, "R2", "Boil the potato on the stove."), (4, "R1", "Wash the lettuce in the sink."))
        p = adapter.build(text, KITCHEN)
        self.assertEqual([s["kind"] for s in p["steps"]],
                         ["interaction", "unsupported", "unsupported", "communication", "unsupported", "official_noop"])
        calls = [(c["skill"], c["args"]) for s in p["steps"] for c in s["calls"]]
        self.assertEqual(calls, [("PutObject", ["Apple", "Fridge"]), ("CleanObject", ["Lettuce"])])   # no pick-up, no open
        self.assertEqual(len(p["steps"]), 6)

    def test_transport_verbs(self):
        p = adapter.build(plan((0, "R1", "Pick up the mug"), (1, "R1", "Bring the mug to the trash"),
                               (2, "R2", "Move the tomato on the countertop")), KITCHEN)
        calls = [(s["robot"], c["skill"], c["args"]) for s in p["steps"] for c in s["calls"]]
        self.assertEqual(calls, [("R1", "PickupObject", ["Mug"]), ("R1", "PutObject", ["Mug", "GarbageCan"]),
                                 ("R2", "PickupObject", ["Tomato"]), ("R2", "PutObject", ["Tomato", "CounterTop"])])

    def test_durative_start_finish_lines(self):
        # the way LaMMA-P's PDDL plan is written as a joint plan: Start = the action, Finish = end marker
        text = plan((0, "R3", "Start slicing the potato with the knife."), (0, "R4", "Start cleaning the plate in the sink."),
                    (1, "R3", "Finish slicing the potato with the knife."), (2, "R4", "Finish cleaning the plate in the sink."),
                    (3, "R3", "Start putting the sliced potato on the plate."), (4, "R3", "Finish putting the sliced potato on the plate."),
                    (5, "R1", "Start identifying electronics."), (6, "R1", "Finish identifying electronics."))
        p = adapter.build(text, KITCHEN)
        self.assertEqual([s["kind"] for s in p["steps"]],
                         ["interaction", "official_noop", "end_marker", "end_marker", "interaction", "end_marker",
                          "unsupported", "end_marker"])
        calls = [(c["skill"], c["args"]) for s in p["steps"] for c in s["calls"]]
        self.assertEqual(calls, [("SliceObject", ["Potato"]), ("CleanObject", ["Plate"]), ("PutObject", ["Potato", "Plate"])])
        self.assertEqual(p["action_steps"], 4)                              # end markers are not actions
        same = adapter.build(plan((0, "R3", "Slice the potato."), (0, "R4", "Clean the plate in the sink."),
                                  (3, "R3", "Put the sliced potato on the plate."), (5, "R1", "Identify electronics.")), KITCHEN)
        self.assertEqual(calls, [(c["skill"], c["args"]) for s in same["steps"] for c in s["calls"]])
        self.assertEqual(p["action_steps"], same["action_steps"])

    def test_tool_phrase_and_location_suffix(self):
        p = adapter.build(plan((0, "R1", "Slice the lettuce with the knife."), (1, "R1", "Go to the light switch location."),
                               (2, "R1", "Go to the unicorn location.")), KITCHEN)
        c = [(c["skill"], c["args"], c["unresolved"]) for s in p["steps"] for c in s["calls"]]
        self.assertEqual(c, [("SliceObject", ["Lettuce"], []), ("GoToObject", ["LightSwitch"], []),
                             ("GoToObject", ["unicorn location"], ["unicorn location"])])


if __name__ == "__main__":
    unittest.main(verbosity=2)
