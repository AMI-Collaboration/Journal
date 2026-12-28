"""AI2-THOR execution, a synchronous port of the official data/aithor_connect/aithor_connect.py.

Kept from the original (line numbers of aithor_connect.py at the commit in official_data/SOURCE.json):
  * scene set-up: reset FloorPlan<N>, Initialize(agentMode="default", snapGrid=False, gridSize=0.5,
    rotateStepDegrees=20, visibilityDistance=100, fieldOfView=90, agentCount=n), each robot
    teleported to random.choice(reachable positions), LookDown 35                  (6-41)
  * counted actions and the success test: PickupObject PutObject ToggleObjectOn ToggleObjectOff
    OpenObject CloseObject SliceObject ThrowObject BreakObject, all with forceAction=True;
    success <=> metadata['errorMessage'] == ""; an exception counts as attempted, not successful
    (88-167)
  * not counted: navigation and rotation, Done, CleanObject (no branch in exec_actions)
  * object choice: re.match(<name>, objectId), first object with a non-zero bounding-box centre for
    PickupObject / GoToObject; first match for the other skills; all StoveKnobs for SwitchOn/Off
    (186-510)
  * skills that walk to their object by themselves: SwitchOn, SwitchOff (not for StoveKnob),
    OpenObject, CloseObject, BreakObject, SliceObject, CleanObject. PickupObject, PutObject and
    ThrowObject do not; the plan has to say GoToObject.
  * the recp_id quirk: GoToObject('Cabinet' | 'Fridge' | 'CounterTop') remembers the object it went
    to, and the next OpenObject / CloseObject act on that object whatever their argument says;
    CloseObject clears it                                                          (293-294, 419-449)
  * navigation: ObjectNavExpertAction towards the closest reachable node, goal threshold 0.25, a new
    node after 8 updates without progress, then a rotation towards the object     (186-294)

Deliberate differences (all listed in README.md):
  * no threads, no sleeps, no frames written: actions run in the order of the joint plan (time step
    by time step, robots of one time step in the order written). The original pushes the actions of
    parallel threads into ONE queue and runs them one at a time too.
  * random.seed(seed) before the robots are placed (the original is unseeded), so every method
    starts from the same state.
  * the original lists objects with list(set(...)) in most skills, so "the first match" depends on
    Python's string hashing; here the order of metadata["objects"] is used.
  * PutObject: the original pairs a de-duplicated id list with the distance list of the un-deduplicated
    one (332-341); here the receptacle nearest to the acting robot is taken, which is what it means.
  * a name that matches no object: the original dies with UnboundLocalError and prints no metric.
    Here the action is logged as attempted and failed (official_would_crash = true).
  * navigation is capped (max_nav_steps); the original loops forever when a robot is stuck.
"""
import hashlib
import json
import math
import random
import re

import numpy as np

COUNTED = {"PickupObject", "PutObject", "ToggleObjectOn", "ToggleObjectOff", "OpenObject", "CloseObject",
           "SliceObject", "ThrowObject", "BreakObject"}
STATE_KEYS = ("name", "objectId", "objectType", "isSliced", "isToggled", "temperature", "ObjectTemperature",
              "isCooked", "isOpen", "isPickedUp", "isBroken", "receptacleObjectIds", "parentReceptacles")
ZERO = {'x': 0.0, 'y': 0.0, 'z': 0.0}


def closest_node(node, nodes, no_robot, clost_node_location):
    """imports_aux_fn.py:17-24 (scipy's cdist replaced by the same Euclidean distance in numpy)."""
    crps = []
    distances = np.linalg.norm(np.asarray(nodes, dtype=float) - np.asarray(node, dtype=float), axis=1)
    dist_indices = np.argsort(np.array(distances))
    for i in range(no_robot):
        pos_index = dist_indices[min((i * 5) + clost_node_location[i], len(dist_indices) - 1)]
        crps.append(nodes[pos_index])
    return crps


def distance_pts(p1, p2):
    """imports_aux_fn.py:26-27."""
    return ((p1[0] - p2[0]) ** 2 + (p1[2] - p2[2]) ** 2) ** 0.5


def slim(obj):
    return {k: obj[k] for k in STATE_KEYS if k in obj}


class ThorRunner:
    def __init__(self, size=300, nav="expert", max_nav_steps=300, controller=None):
        self.size, self.nav, self.max_nav_steps = size, nav, max_nav_steps
        self.c = controller
        self.version = None

    # ---------------------------------------------------------------- scene
    def start(self, floor_plan, n_agents, seed=0):
        import ai2thor
        from ai2thor.controller import Controller
        self.version = ai2thor.__version__
        if getattr(self, "dead", None):               # the previous run killed the simulator: start a new one
            self.stop()
        self.dead = None
        if self.c is None:
            self.c = Controller(height=self.size, width=self.size)
        c = self.c
        c.reset("FloorPlan" + str(floor_plan))
        ev = c.step(dict(action='Initialize', agentMode="default", snapGrid=False, gridSize=0.5,
                         rotateStepDegrees=20, visibilityDistance=100, fieldOfView=90, agentCount=n_agents))
        self.n = n_agents
        reachable_positions_ = c.step(action="GetReachablePositions").metadata["actionReturn"]
        self.reachable = [(p["x"], p["y"], p["z"]) for p in reachable_positions_]
        rng = random.Random(seed)
        spawn = []
        for i in range(n_agents):
            init_pos = rng.choice(reachable_positions_)
            c.step(dict(action="Teleport", position=init_pos, agentId=i))
            spawn.append(init_pos)
        for i in range(n_agents):
            c.step(action="LookDown", degrees=35, agentId=i)
        self.recp_id = None
        self.trace = []
        objs = c.last_event.metadata["objects"]
        init = sorted((o["objectId"], round(o["position"]["x"], 2), round(o["position"]["y"], 2),
                       round(o["position"]["z"], 2), bool(o.get("isToggled")), bool(o.get("isOpen")),
                       bool(o.get("isSliced")), bool(o.get("isBroken")), bool(o.get("isPickedUp"))) for o in objs)
        return {"floor_plan": floor_plan, "n_agents": n_agents, "seed": seed, "ai2thor_version": self.version,
                "agents_in_scene": len(getattr(ev, "events", [])) or 1,
                "scene_types": sorted({o["objectType"] for o in objs}),
                "initial_state_sha256": hashlib.sha256(json.dumps(init).encode()).hexdigest(),
                "robot_spawn": spawn}

    def objects(self, agent=None):
        ev = self.c.last_event
        if agent is not None and hasattr(ev, "events"):
            return ev.events[agent].metadata["objects"]
        return ev.metadata["objects"]

    # ---------------------------------------------------------------- object choice (as the original)
    def _first(self, name, need_center=False):
        found = None
        for obj in self.objects():
            try:
                hit = re.match(name, obj["objectId"]) is not None
            except re.error:
                hit = False
            if hit:
                found = obj
                if not need_center or obj["axisAlignedBoundingBox"]["center"] != ZERO:
                    break
        return found

    def _all(self, name):
        return [o for o in self.objects() if re.match(re.escape(name), o["objectId"])]

    # ---------------------------------------------------------------- low level
    def _log(self, step, call, action, **kw):
        rec = {"t": step["t"], "robot": step["robot"], "agent": step["agent"], "plan_step": step["text"],
               "skill": call["skill"], "skill_args": call["args"], "action": action, "counted": action in COUNTED,
               "success": None, "error": "", "official_would_crash": False}
        rec.update(kw)
        self.trace.append(rec)
        return rec

    def _interact(self, step, call, action, object_id=None, **kw):
        """One counted simulator action: total_exec += 1, success <=> errorMessage == ""."""
        rec = self._log(step, call, action, objectId=object_id)
        if step["agent"] >= self.n or step["agent"] < 0:
            rec.update(success=False, official_would_crash=True,
                       error=f"{step['robot']} is not one of the {self.n} robots of this task")
            return rec
        try:
            args = dict(action=action, agentId=step["agent"], forceAction=True, **kw)
            if object_id is not None:
                args["objectId"] = object_id
            ev = self.c.step(**args)
            rec["error"] = ev.metadata['errorMessage'] or ""
            rec["success"] = rec["error"] == ""
        except Exception as e:                       # the original: print(e), no success_exec
            rec.update(success=False, error=f"{type(e).__name__}: {e}"[:300])
            self._check_dead(e, rec)
        return rec

    def _check_dead(self, e, rec):
        """A simulator action that never returns (TimeoutError) kills the Unity process. The original
        script keeps going: every later action raises, is counted as attempted and not successful,
        and the final state is the last one the simulator reported. Same here."""
        if isinstance(e, (TimeoutError, BrokenPipeError, OSError)) or "closed file" in str(e):
            self.dead = f"{rec['action']} {rec.get('objectId')} by {rec['robot']} at t={rec['t']}: {type(e).__name__}"
            rec["simulator_stopped"] = True

    def _missing(self, step, call, action, name):
        return self._log(step, call, action, success=False, official_would_crash=True,
                         error=f"no object of the scene matches {name!r} "
                               "(the original code raises UnboundLocalError here)")

    # ---------------------------------------------------------------- skills
    def go_to(self, step, call, dest_obj, by_id=False):
        """GoToObject (186-294). Never counted in Exe."""
        agent = step["agent"]
        rec = self._log(step, call, "GoToObject", target=dest_obj, nav_steps=0)
        if agent >= self.n or agent < 0:
            rec.update(success=False, error=f"{step['robot']} is not one of the {self.n} robots of this task")
            return None
        if by_id:
            obj = next((o for o in self.objects() if o["objectId"] == dest_obj), None)
        else:
            obj = self._first(dest_obj, need_center=True)
        if obj is None:
            rec.update(success=False, official_would_crash=True,
                       error=f"no object of the scene matches {dest_obj!r}")
            return None
        if by_id and "|" in dest_obj:                 # 204-208: centre taken from the id itself
            p = dest_obj.split("|")
            center = {'x': float(p[1]), 'y': float(p[2]), 'z': float(p[3])}
        else:
            center = obj["axisAlignedBoundingBox"]["center"]
        dest = [center['x'], center['y'], center['z']]
        rec["objectId"] = obj["objectId"]
        c = self.c
        clost = [0]
        crp = closest_node(dest, self.reachable, 1, clost)

        def loc():
            m = c.last_event.events[agent].metadata["agent"]
            return [m["position"]["x"], m["position"]["y"], m["position"]["z"]], m["rotation"]["y"]

        if self.nav == "teleport":
            for k in range(15):
                crp = closest_node(dest, self.reachable, 1, [k])
                ev = c.step(dict(action="Teleport", position=dict(x=crp[0][0], y=crp[0][1], z=crp[0][2]), agentId=agent))
                if ev.metadata["lastActionSuccess"]:
                    break
        else:
            dist, count, n = 10.0, 0, 0
            while dist > 0.25 and n < self.max_nav_steps:
                prev = dist
                dist = distance_pts(loc()[0], crp[0])
                if dist <= 0.25:
                    break
                if abs(dist - prev) < 0.2:
                    count += 1
                else:
                    count = 0
                if count < 8:
                    try:
                        ev = c.step(dict(action='ObjectNavExpertAction',
                                         position=dict(x=crp[0][0], y=crp[0][1], z=crp[0][2]), agentId=agent))
                        nxt = ev.metadata['actionReturn']
                        if nxt is not None:
                            c.step(action=nxt, agentId=agent, forceAction=True)
                    except Exception as e:
                        rec["error"] = f"{type(e).__name__}: {e}"
                        break
                else:
                    clost[0] += 1
                    count = 0
                    crp = closest_node(dest, self.reachable, 1, clost)
                n += 1
            rec["nav_steps"] = n
        pos, rot = loc()
        rec["reached"] = distance_pts(pos, crp[0]) <= 0.25
        vec = [dest[0] - pos[0], dest[2] - pos[2]]
        if np.linalg.norm(vec) > 1e-6:                # 277-290
            unit = np.asarray(vec) / np.linalg.norm(vec)
            angle = math.atan2(np.linalg.det([unit, [0, 1]]), np.dot(unit, [0, 1]))
            angle = (360 * angle / (2 * np.pi) + 360) % 360
            rot_angle = angle - rot
            c.step(action="RotateRight" if rot_angle > 0 else "RotateLeft", degrees=abs(rot_angle), agentId=agent)
        rec["success"] = bool(rec["reached"]) or self.nav == "teleport"
        if not by_id and dest_obj in ("Cabinet", "Fridge", "CounterTop"):
            self.recp_id = obj["objectId"]
        return obj["objectId"]

    def run_call(self, step, call):
        skill, args = call["skill"], call["args"]
        name = args[0] if args else ""
        if skill == "GoToObject":
            self.go_to(step, call, name)
        elif skill == "PickupObject":                                   # 296-322
            obj = self._first(name, need_center=True) if name else None
            if obj is None:
                return self._missing(step, call, "PickupObject", name)
            self._interact(step, call, "PickupObject", obj["objectId"])
        elif skill == "PutObject":                                      # 324-350
            recp = args[1] if len(args) > 1 else ""
            best = None
            if recp and step["agent"] < self.n:
                for o in self.objects(step["agent"]):
                    try:
                        hit = re.match(recp, o["objectId"]) is not None
                    except re.error:
                        hit = False
                    if hit and (best is None or o["distance"] < best["distance"]):
                        best = o
            if best is None:
                return self._missing(step, call, "PutObject", recp)
            self._interact(step, call, "PutObject", best["objectId"])
        elif skill in ("SwitchOn", "SwitchOff"):                        # 352-406
            action = "ToggleObjectOn" if skill == "SwitchOn" else "ToggleObjectOff"
            if name == "StoveKnob":
                knobs = self._all(name)
                if not knobs:
                    return self._missing(step, call, action, name)
                for o in knobs:
                    if skill == "SwitchOn":
                        self.go_to(step, call, o["objectId"], by_id=True)
                    self._interact(step, call, action, o["objectId"])
            else:
                obj = self._first(name) if name else None
                if obj is None:
                    return self._missing(step, call, action, name)
                self.go_to(step, call, obj["objectId"], by_id=True)
                self._interact(step, call, action, obj["objectId"])
        elif skill in ("OpenObject", "CloseObject"):                    # 408-450
            obj = self._first(name) if name else None
            oid = obj["objectId"] if obj else None
            if self.recp_id is not None:
                oid = self.recp_id
            if oid is None:
                return self._missing(step, call, skill, name)
            self.go_to(step, call, oid, by_id=True)
            self._interact(step, call, skill, oid)
            if skill == "CloseObject":
                self.recp_id = None
        elif skill in ("BreakObject", "SliceObject"):                   # 452-481
            obj = self._first(name) if name else None
            if obj is None:
                return self._missing(step, call, skill, name)
            self.go_to(step, call, obj["objectId"], by_id=True)
            self._interact(step, call, skill, obj["objectId"])
        elif skill == "CleanObject":                                    # 483-496: queued, never executed
            obj = self._first(name) if name else None
            if obj is None:
                return self._missing(step, call, "CleanObject", name)
            self.go_to(step, call, obj["objectId"], by_id=True)
            self._log(step, call, "CleanObject", objectId=obj["objectId"], success=None,
                      error="queued by the official skill; exec_actions has no CleanObject branch")
        elif skill == "ThrowObject":                                    # 498-510, 145-151
            obj = self._first(name) if name else None
            if obj is None:
                return self._missing(step, call, "ThrowObject", name)
            self._interact(step, call, "ThrowObject", None, moveMagnitude=7)
        else:
            self._log(step, call, skill, success=False, error="not an official skill")

    # ---------------------------------------------------------------- plan
    def execute(self, plan):
        """Run the adapter's plan. -> (trace, final object states)."""
        after_stop = {"SwitchOn": "ToggleObjectOn", "SwitchOff": "ToggleObjectOff"}
        for step in sorted(plan["steps"], key=lambda s: (s["t"], s["line"])):
            for call in step["calls"]:
                if self.dead:
                    self._log(step, call, after_stop.get(call["skill"], call["skill"]), success=False,
                              error="simulator stopped earlier: " + self.dead)
                    continue
                try:
                    self.run_call(step, call)
                except Exception as e:                # a navigation step that never returned
                    rec = self.trace[-1] if self.trace else self._log(step, call, call["skill"])
                    rec.update(success=False, error=f"{type(e).__name__}: {e}"[:300])
                    self._check_dead(e, rec)
                    if not self.dead:
                        raise
        for _ in range(3):                            # end_thread.py:2-6 sends Done before reading the state
            if self.dead:
                break
            try:
                self.c.step(action="Done")
            except Exception:
                break
        return self.trace, [slim(o) for o in self.c.last_event.metadata["objects"]]

    def stop(self):
        if self.c is not None:
            try:
                self.c.stop()
            except Exception:
                pass
            self.c = None
