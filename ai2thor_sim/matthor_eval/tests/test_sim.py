"""Tests that run AI2-THOR (FloorPlan15, the kitchen of "Put apple in fridge and switch off the light").
Skipped when ai2thor cannot be imported.

  python -m unittest tests.test_sim -v
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import adapter          # noqa: E402
import metrics as M     # noqa: E402
import official         # noqa: E402
from test_offline import plan, GT_APPLE   # noqa: E402

try:
    import ai2thor      # noqa: F401
    from executor import ThorRunner
    HAVE_SIM = True
except Exception:
    HAVE_SIM = False

FULL = plan((0, "R1", "Pick up the apple on the counter."), (0, "R2", "Switch off the light."),
            (1, "R1", "Open the fridge."), (2, "R1", "Put the apple in the fridge."), (3, "R1", "Close the fridge."))


@unittest.skipUnless(HAVE_SIM, "ai2thor is not installed in this interpreter")
class Simulator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runner = ThorRunner()

    @classmethod
    def tearDownClass(cls):
        cls.runner.stop()

    def run_plan(self, text, seed=0, n=3, fp=15):
        env = self.runner.start(fp, n, seed)
        p = adapter.build(text, env["scene_types"])
        trace, final = self.runner.execute(p)
        return env, p, trace, final

    def test_same_initial_environment(self):                              # test 2
        a = self.runner.start(15, 3, 0)
        b = self.runner.start(15, 3, 0)
        self.assertEqual(a["initial_state_sha256"], b["initial_state_sha256"])
        self.assertEqual(a["robot_spawn"], b["robot_spawn"])              # same seed, same robot positions
        self.assertEqual(a["scene_types"], b["scene_types"])
        self.assertEqual(a["agents_in_scene"], 3)
        c = self.runner.start(15, 3, 1)
        self.assertEqual(a["initial_state_sha256"], c["initial_state_sha256"])   # objects do not depend on the seed
        self.assertNotEqual(a["robot_spawn"], c["robot_spawn"])
        # the initial state does not satisfy the task by itself
        self.assertLess(M.gcr_paper(self.runner.execute(adapter.build("", a["scene_types"]))[1], GT_APPLE)["GCR"], 1.0)

    def test_all_goals_met(self):                                         # test 3
        env, p, trace, final = self.run_plan(FULL)
        self.assertEqual(M.exe_original(trace)["Exe"], 1.0, [a for a in trace if a["counted"] and not a["success"]])
        o, q = M.gcr_original(final, GT_APPLE), M.gcr_paper(final, GT_APPLE)
        self.assertEqual(q["GCR"], 1.0); self.assertEqual(o["GCR"], 1.0)
        self.assertEqual(M.append_trans_ctr(p["code_plan"]), 1)
        self.assertEqual(M.success(o["GCR"], M.ru_original(1, 0, 0)[0]), {"TCR": 1, "SR_SMART_LLM": 1, "SR_LAMMA_P": 1})
        if official.available():                                          # test 10 on a real final state
            x = M.exe_original(trace)
            ref = official.run_end_thread(final, GT_APPLE, x["successful_actions"], x["attempted_actions"], 1, 0, 0)
            self.assertEqual(ref, {"SR": 1.0, "TC": 1.0, "GCR": 1.0, "Exec": 1.0, "RU": 1.0})

    def test_some_goals_met(self):                                        # test 4
        env, p, trace, final = self.run_plan(plan((0, "R2", "Switch off the light.")))
        self.assertEqual(M.gcr_original(final, GT_APPLE)["GCR"], 0.5)
        self.assertEqual(M.gcr_paper(final, GT_APPLE)["GCR"], 0.5)
        self.assertEqual(M.exe_original(trace)["Exe"], 1.0)

    def test_action_that_cannot_be_executed(self):                        # test 5
        text = plan((0, "R1", "Pick up the apple."), (1, "R1", "Put the apple in the fridge."),   # fridge is closed
                    (2, "R2", "Put the mug on the counter."))                                      # holds nothing
        env, p, trace, final = self.run_plan(text)
        x = M.exe_original(trace)
        self.assertEqual((x["attempted_actions"], x["successful_actions"]), (3, 1))
        self.assertTrue(all(a["error"] for a in x["failed_actions"]))
        self.assertEqual(M.gcr_paper(final, GT_APPLE)["satisfied_goal_conditions"], 0)   # nothing was repaired

    def test_parallel_and_sequential(self):                               # test 6
        par = plan((0, "R1", "Slice the lettuce."), (0, "R2", "Switch off the light."))
        seq = plan((0, "R1", "Slice the lettuce."), (1, "R2", "Switch off the light."))
        gt_ = [{"name": "Lettuce", "contains": [], "state": "SLICED"}, {"name": "LightSwitch", "contains": [], "state": "OFF"}]
        res = []
        for text in (par, seq):
            env, p, trace, final = self.run_plan(text)
            res.append((M.gcr_paper(final, gt_)["GCR"], M.exe_original(trace)["Exe"], M.append_trans_ctr(p["code_plan"])))
        self.assertEqual(res[0][:2], res[1][:2])                          # same final state and executability
        self.assertEqual((res[0][2], res[1][2]), (1, 2))                  # different transition count
        self.assertEqual(res[0][0], 1.0)

    def test_object_that_does_not_exist(self):                            # test 7
        env, p, trace, final = self.run_plan(plan((0, "R1", "Pick up the unicorn."), (1, "R1", "Go to the unicorn."),
                                                  (2, "R9", "Switch off the light.")))
        counted = [a for a in trace if a["counted"]]
        self.assertEqual([a["success"] for a in counted], [False, False])
        self.assertTrue(all(a["official_would_crash"] for a in counted))
        self.assertIn("no object", counted[0]["error"]); self.assertIn("R9", counted[1]["error"])
        self.assertEqual(M.exe_original(trace)["Exe"], 0.0)

    def test_empty_plan(self):                                            # test 8
        env, p, trace, final = self.run_plan("### Joint Plan")
        self.assertEqual(trace, [])
        self.assertIsNone(M.exe_original(trace)["Exe"])
        self.assertEqual(M.gcr_paper(final, GT_APPLE)["GCR"], 0.0)        # light is on, apple is on the counter

    def test_several_objects_with_the_same_name(self):                    # test 9
        env, p, trace, final = self.run_plan(plan((0, "R1", "Open the cabinet.")))
        cabinets = [o for o in final if o["objectType"] == "Cabinet"]
        self.assertGreater(len(cabinets), 3)
        self.assertEqual(sum(o["isOpen"] for o in cabinets), 1)           # the skill acts on one object
        gt_ = [{"name": "Cabinet", "contains": [], "state": "OPENED"}, {"name": "Cabinet", "contains": [], "state": "CLOSED"}]
        o, q = M.gcr_original(final, gt_), M.gcr_paper(final, gt_)
        self.assertEqual(o["satisfied_goal_conditions"], len(cabinets))   # public code: one count per matching object
        self.assertGreater(o["GCR"], 1.0)
        self.assertEqual(q["GCR"], 1.0)

    def test_unsupported_steps_and_clean_are_not_sent(self):
        env, p, trace, final = self.run_plan(plan((0, "R1", "Wash the lettuce in the sink."), (1, "R1", "Give the lettuce to R2.")))
        self.assertEqual([a["action"] for a in trace if a["counted"]], [])
        self.assertIsNone(M.exe_original(trace)["Exe"])
        self.assertEqual(M.exe_paper(trace, p["steps"])["Exe"], 0.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
