"""Multi-room replay: one AI2-THOR simulator per room, robots that walk out of one room and into
another, and objects carried across. Records one video with every room's top view side by side.

    ~/miniconda3/bin/python replay_rooms.py --task test_cross_room

Output: ai2thor_sim/screenshot/replay/<task>_rooms/{<task>_rooms.mp4, log.json}

How a house is faked out of single-room iTHOR scenes (ai2thor 2.7.2):
  * Every room runs as its own simulator with one agent slot per robot, so robot Rk is agent k-1
    (same body colour) in every room. A robot that is not in a room is parked far outside it.
  * Going to another room = walk to the door cell of the current room, get parked there, appear at
    the door cell of the other room. The door cell is the reachable cell next to the real door of
    the scene (doors.json, made by find_doors.py) unless the plan sets "door" for the room; a scene
    with no known door falls back to where it spawns its default agent. A scene with two doors
    uses the first one in doors.json. There is no corridor and no travel time.
  * An object in the hand cannot cross simulators. It stays in the parked agent's hand (so it is
    gone from the room it left) and an object of the same type is created in the hand in the new
    room with CreateObject. It is the same type, not the same instance: its look can differ and
    its state (sliced, dirty, filled ...) is not carried over.
  * Moving inside a room, acting, and the limits (no robot types, steps run one after another)
    are the same as in replay_plan.py.
"""
import argparse
import collections
import json
import math
import os
import shutil
import subprocess
import sys

from ai2thor.controller import Controller
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
OUT_ROOT = os.path.join(os.path.dirname(HERE), "screenshot", "replay")
sys.path.insert(0, HERE)
from replay_plan import ACTION, COLORS, F_BIG, F_SMALL, GRID, CEILING_GAP  # noqa: E402

W, H = 640, 480          # simulator frame
TW, TH, BAR = 480, 360, 96  # tile in the video
ABS = "Collaborate-Dont-Assign/experiment/image/downscale/abstract"
_DOORS_FILE = os.path.join(HERE, "doors.json")
DOORS = json.load(open(_DOORS_FILE, encoding="utf-8")) if os.path.exists(_DOORS_FILE) else {}

PLANS = {
    # Test of the two cross-room mechanisms. The four steps are R2's steps of the run2 CDA plan for
    # task1_abstract (4 robots); the other robots' steps are left out, and the put-down place
    # (coffee table) is chosen here because the plan sentence does not name one.
    "test_cross_room": {
        "task": "TEST: robot moves between rooms and carries an object (R2's steps of task1_abstract, run2)",
        "rooms": {"kitchen": {"scene": "FloorPlan14", "positions": f"{ABS}/task1/n_4/task1_abstract_FP14_positions.json"},
                  "living room": {"scene": "FloorPlan214", "positions": f"{ABS}/task1/n_4/task1_abstract_FP214_positions.json"}},
        "robots": {"R1": "kitchen", "R2": "living room"},
        "steps": [
            {"t": 0, "robot": "R2", "src": "[LOCAL] Move to the kitchen.", "acts": [("Go", "kitchen", {})]},
            {"t": 1, "robot": "R2", "src": "[LOCAL] Pick up the bread on the counter in the kitchen.",
             "acts": [("Pickup", "Bread", {"where": "CounterTop"})]},
            {"t": 2, "robot": "R2", "src": "[HELP] Bring the bread for R1 to the living room.",
             "acts": [("Go", "living room", {})]},
            {"t": 3, "robot": "R2", "src": "[LOCAL] Put down the bread.", "acts": [("Put", "CoffeeTable", {})]},
        ],
        "goals": [{"name": "bread in the living room (on the coffee table)", "in": ["Bread", "CoffeeTable"], "room": "living room"},
                  {"name": "bread gone from the kitchen", "absent": "Bread", "room": "kitchen"}],
    },
    # Whole CDA plan of task1_abstract, 4 robots (origin/main results/final/run1/4robot/abstract/task1).
    # One hand per robot, so R1's "the bread and the lettuce" is done as two pick-up/put-down trips.
    # The plan does not say where in the living room things are put down: the coffee table is chosen here.
    # R1 is a fixed Gripper in the task; the replay does not enforce that and lets it walk to the counter.
    "task1_abstract_n4": {
        "task": "task1_abstract (4 robots): leaving for work in 10 min - put something to eat and my work things in the living room",
        "rooms": {"kitchen": {"scene": "FloorPlan14", "positions": f"{ABS}/task1/n_4/task1_abstract_FP14_positions.json"},
                  "living room": {"scene": "FloorPlan214", "positions": f"{ABS}/task1/n_4/task1_abstract_FP214_positions.json"},
                  "bathroom": {"scene": "FloorPlan402", "positions": f"{ABS}/task1/n_4/task1_abstract_FP402_positions.json"},
                  "bedroom": {"scene": "FloorPlan302", "positions": f"{ABS}/task1/n_4/task1_abstract_FP302_positions.json"}},
        "robots": {"R1": "kitchen", "R2": "living room", "R3": "bathroom", "R4": "bedroom"},
        "steps": [
            {"t": 0, "robot": "R1", "src": "[LOCAL] Pick up the bread and the lettuce on the counter. / [t=1] Put down the bread and the lettuce on the counter. (trip 1: bread)",
             "acts": [("Pickup", "Bread", {"where": "CounterTop"}), ("Put", "CounterTop", {})]},
            {"t": 0, "robot": "R2", "src": "[LOCAL] Move to the kitchen.", "acts": [("Go", "kitchen", {})]},
            {"t": 0, "robot": "R4", "src": "[LOCAL] Pick up the laptop on the desk.",
             "acts": [("Pickup", "Laptop", {"where": "Desk"})]},
            {"t": 1, "robot": "R1", "src": "(same two batched steps, trip 2: lettuce)",
             "acts": [("Pickup", "Lettuce", {"where": "CounterTop"}), ("Put", "CounterTop", {})]},
            {"t": 1, "robot": "R2", "src": "[LOCAL] Pick up the bread on the counter in the kitchen.",
             "acts": [("Pickup", "Bread", {"where": "CounterTop"})]},
            {"t": 2, "robot": "R1", "src": "[ASK_HELP] Ask R2 to bring the bread to the living room.",
             "acts": [("Ask", None, {"named": "R2", "skip": "a message, no physical action"})]},
            {"t": 2, "robot": "R2", "src": "[HELP] Bring the bread for R1 to the living room.",
             "acts": [("Go", "living room", {})]},
            {"t": 3, "robot": "R2", "src": "[LOCAL] Put down the bread.", "acts": [("Put", "CoffeeTable", {})]},
            {"t": 3, "robot": "R4", "src": "[LOCAL] Bring the laptop to the living room.",
             "acts": [("Go", "living room", {})]},
            {"t": 4, "robot": "R4", "src": "[LOCAL] Put down the laptop in the living room.",
             "acts": [("Put", "CoffeeTable", {})]},
        ],
        "goals": [{"name": "bread in the living room", "in": ["Bread", "CoffeeTable"], "room": "living room"},
                  {"name": "laptop in the living room", "in": ["Laptop", "CoffeeTable"], "room": "living room"},
                  {"name": "laptop gone from the bedroom", "absent": "Laptop", "room": "bedroom"}],
    },
    # Shortest abstract CDA plan on origin/main (3 actions): run2, 2 robots, task3_abstract.
    # R1 (Gripper, kitchen) has no step in the final plan: its coffee steps were dropped.
    # The goals below only cover what the plan does; "bring me something to drink" is not in the plan.
    "task3_abstract_n2_run2": {
        "task": "task3_abstract (2 robots, run2): video call in 5 min, room is dark, tidy the desk, bring a drink",
        "rooms": {"kitchen": {"scene": "FloorPlan6", "positions": f"{ABS}/task3/n_2/task3_abstract_FP6_positions.json"},
                  "bedroom": {"scene": "FloorPlan316", "positions": f"{ABS}/task3/n_2/task3_abstract_FP316_positions.json"}},
        "robots": {"R1": "kitchen", "R2": "bedroom"},
        # the task says the room is dark, but FloorPlan316 starts with the desk lamp on
        "init": [("bedroom", "ToggleOff", "DeskLamp")],
        "steps": [
            {"t": 0, "robot": "R2", "src": "[LOCAL] Turn on the lamp on the desk.",
             "acts": [("ToggleOn", "DeskLamp", {"where": "Desk"})]},
            {"t": 1, "robot": "R2", "src": "[LOCAL] Pick up the laptop on the desk.",
             "acts": [("Pickup", "Laptop", {"where": "Desk"})]},
            {"t": 2, "robot": "R2", "src": "[LOCAL] Put down the laptop on the desk.",
             "acts": [("Put", "Desk", {})]},
        ],
        "goals": [{"name": "desk lamp on", "toggled": ["DeskLamp", True], "room": "bedroom"},
                  {"name": "laptop on the desk", "in": ["Laptop", "Desk"], "room": "bedroom"}],
    },
}


class Room:
    def __init__(self, name, spec, labels):
        self.name, self.scene, self.labels = name, spec["scene"], labels
        self.c = Controller(scene=self.scene, agentCount=len(labels), width=W, height=H, snapToGrid=False)
        a0 = self.c.last_event.events[0].metadata["agent"]["position"]
        b = self.c.last_event.metadata["sceneBounds"]
        self.size = max(b["size"]["z"] / 2, b["size"]["x"] / 2 / (W / H)) * 1.05
        self.cam = dict(x=b["center"]["x"], y=b["center"]["y"] + b["size"]["y"] / 2 - CEILING_GAP, z=b["center"]["z"])
        self.c.step(action="AddThirdPartyCamera", position=self.cam, rotation=dict(x=90, y=0, z=0),
                    fieldOfView=60, orthographic=True, orthographicSize=self.size)
        cells = self.c.step(action="GetReachablePositions", agentId=0).metadata["actionReturn"]
        self.y = cells[0]["y"]
        self.cells = {(round(p["x"], 2), round(p["z"], 2)) for p in cells}
        # door cell: "door" of the plan, else the real door of the scene (doors.json, made by
        # find_doors.py), else the default agent's spawn point
        real = DOORS.get(self.scene) or []
        if spec.get("door"):
            door, self.door_source = spec["door"], "plan"
        elif real:
            door, self.door_source = real[0]["cell"], "scene door " + real[0]["name"].split("|")[0]
        else:
            door, self.door_source = (a0["x"], a0["z"]), "agent spawn point (no door known for this scene)"
            print(f"WARNING: no door in doors.json for {self.scene}; run find_doors.py {self.scene}")
        self.door = self.nearest_cell(*door)
        self.start = {}
        if spec.get("positions") and os.path.exists(os.path.join(REPO, spec["positions"])):
            with open(os.path.join(REPO, spec["positions"]), encoding="utf-8-sig") as f:
                for v in json.load(f).values():
                    self.start.setdefault(v["robot_label"], v)

    # --- simulator helpers (agent index i) ---
    def step(self, **kw):
        try:
            return self.c.step(**kw)
        except ValueError:
            return self.c.last_event

    def ok(self):
        return bool(self.c.last_event.metadata["lastActionSuccess"])

    def err(self):
        return (self.c.last_event.metadata.get("errorMessage") or "").strip().replace("\n", " ")[:160]

    def meta(self, i):
        return self.c.last_event.events[i].metadata

    def objects(self, i=0):
        return self.meta(i)["objects"]

    def obj(self, oid, i=0):
        return next((o for o in self.objects(i) if o["objectId"] == oid), None)

    def agent(self, i):
        a = self.meta(i)["agent"]
        return a["position"]["x"], a["position"]["z"], a["rotation"]["y"], a["cameraHorizon"]

    def hand(self, i):
        inv = self.meta(i).get("inventoryObjects") or []
        return inv[0] if inv else None

    def teleport(self, i, x, z, yaw, horizon, force=False):
        self.step(action="TeleportFull", agentId=i, x=x, y=self.y, z=z, rotation=dict(x=0, y=yaw, z=0),
                  horizon=horizon, forceAction=force)
        return self.ok()

    def park(self, i):
        self.teleport(i, self.cam["x"] + 40 + 6 * i, self.cam["z"] + 40, 0, 0, force=True)

    def nearest_cell(self, x, z):
        return min(self.cells, key=lambda c: (c[0] - x) ** 2 + (c[1] - z) ** 2)

    def path(self, a, b):
        prev, q = {a: None}, collections.deque([a])
        while q:
            cur = q.popleft()
            if cur == b:
                out = []
                while cur is not None:
                    out.append(cur)
                    cur = prev[cur]
                return out[::-1]
            for dx, dz in ((GRID, 0), (-GRID, 0), (0, GRID), (0, -GRID)):
                nx = (round(cur[0] + dx, 2), round(cur[1] + dz, 2))
                if nx in self.cells and nx not in prev:
                    prev[nx] = cur
                    q.append(nx)
        return None

    def to_px(self, x, z):
        return (TW / 2 + (x - self.cam["x"]) / (self.size * W / H) * TW / 2, TH / 2 - (z - self.cam["z"]) / self.size * TH / 2)


class House:
    def __init__(self, task, fps=8):
        self.task, self.spec, self.fps = task, PLANS[task], fps
        self.labels = sorted(self.spec["robots"])
        self.out = os.path.join(OUT_ROOT, f"{task}_rooms")
        self.frames = os.path.join(self.out, "frames")
        shutil.rmtree(self.out, ignore_errors=True)
        os.makedirs(self.frames)
        self.rooms = {n: Room(n, s, self.labels) for n, s in self.spec["rooms"].items()}
        self.at = dict(self.spec["robots"])        # robot -> room it is in
        self.carry = {}                            # robot -> objectType in its hand
        self.k, self.log = 0, []
        for i, lab in enumerate(self.labels):
            for name, room in self.rooms.items():
                if self.at[lab] != name:
                    room.park(i)
                    continue
                s = room.start.get(lab)
                if s and not room.teleport(i, s["position"]["x"], s["position"]["z"], s["rotation"]["y"], s["cameraHorizon"]):
                    room.teleport(i, s["position"]["x"], s["position"]["z"], s["rotation"]["y"], s["cameraHorizon"], force=True)
                elif not s:
                    self.place_near(room, i, room.door)
        # "init": scene state the task text assumes but the scene does not start in, e.g. a lamp that
        # the task calls off. Each entry is (room, "ToggleOff" | "ToggleOn", objectType).
        self.init_log = []
        for rname, verb, typ in self.spec.get("init", []):
            room = self.rooms[rname]
            for o in [o for o in room.objects(0) if o["objectType"] == typ]:
                ev = room.step(action="ToggleObjectOff" if verb == "ToggleOff" else "ToggleObjectOn",
                               objectId=o["objectId"], forceAction=True, agentId=0)
                self.init_log.append({"room": rname, "verb": verb, "objectId": o["objectId"]})
        self.snap(None, self.spec["task"], "", hold=2.0)

    def idx(self, who):
        return self.labels.index(who)

    def place_near(self, room, i, cell, yaw=0):
        for cx, cz in sorted(room.cells, key=lambda c: (c[0] - cell[0]) ** 2 + (c[1] - cell[1]) ** 2)[:30]:
            if room.teleport(i, cx, cz, yaw, 20):
                return True
        return False

    # ---------- recording ----------
    def snap(self, who, line1, line2, status=None, hold=0.0):
        names = list(self.rooms)
        cols = 2 if len(names) > 2 else len(names)
        rows = math.ceil(len(names) / cols)
        img = Image.new("RGB", ((cols + 1) * TW, rows * TH + BAR), (18, 18, 22))
        d = ImageDraw.Draw(img)
        active = self.at[who] if who else None
        for n, name in enumerate(names):
            room = self.rooms[name]
            ox, oy = (n % cols) * TW, (n // cols) * TH
            top = Image.fromarray(room.c.last_event.events[0].third_party_camera_frames[0]).convert("RGB").resize((TW, TH))
            img.paste(top, (ox, oy))
            for j, lab in enumerate(self.labels):
                if self.at[lab] != name:
                    continue
                x, z, _, _ = room.agent(j)
                px, py = room.to_px(x, z)
                r = 10 if lab == who else 7
                d.ellipse([ox + px - r, oy + py - r, ox + px + r, oy + py + r], fill=COLORS[j % len(COLORS)], outline=(255, 255, 255), width=2)
                tag = lab + (f" [{self.carry[lab]}]" if lab in self.carry else "")
                d.text((ox + px + r + 2, oy + py - 9), tag, font=F_SMALL, fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))
            dx, dz = room.to_px(*room.door)
            d.rectangle([ox + dx - 6, oy + dz - 6, ox + dx + 6, oy + dz + 6], outline=(255, 230, 80), width=2)
            d.text((ox + dx + 9, oy + dz - 8), "door", font=F_SMALL, fill=(255, 230, 80), stroke_width=2, stroke_fill=(0, 0, 0))
            d.text((ox + 8, oy + 6), f"{name} ({room.scene})", font=F_SMALL, fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))
            d.rectangle([ox, oy, ox + TW - 1, oy + TH - 1], outline=(255, 230, 80) if name == active else (60, 60, 70),
                        width=4 if name == active else 1)
        if who:
            room, i = self.rooms[active], self.idx(who)
            ego = Image.fromarray(room.c.last_event.events[i].frame).convert("RGB").resize((TW, TH))
            img.paste(ego, (cols * TW, 0))
            d.text((cols * TW + 8, 6), f"{who} camera - {active}", font=F_SMALL, fill=COLORS[i % len(COLORS)], stroke_width=2, stroke_fill=(0, 0, 0))
        y0 = rows * TH
        d.text((10, y0 + 8), line1[:150], font=F_BIG, fill=(240, 240, 240))
        d.text((10, y0 + 36), line2[:180], font=F_SMALL, fill=(180, 180, 190))
        if status:
            col = {"OK": (70, 200, 110), "FORCED": (240, 190, 60), "SKIP": (150, 150, 160)}.get(status.split()[0], (240, 80, 80))
            d.text((10, y0 + 62), status[:180], font=F_BIG, fill=col)
        for _ in range(max(1, int(round(hold * self.fps)))):
            img.save(os.path.join(self.frames, f"f_{self.k:05d}.png"))
            self.k += 1

    # ---------- moving inside a room ----------
    def walk(self, who, cell, line1, line2):
        room, i = self.rooms[self.at[who]], self.idx(who)
        x0, z0, _, _ = room.agent(i)
        route = room.path(room.nearest_cell(x0, z0), cell) or []
        for (px, pz), (qx, qz) in zip(route, route[1:]):
            if room.teleport(i, qx, qz, math.degrees(math.atan2(qx - px, qz - pz)) % 360, 20):
                self.snap(who, line1, line2)

    def look_at(self, room, x, z, o):
        dx, dz = o["position"]["x"] - x, o["position"]["z"] - z
        pitch = math.degrees(math.atan2(room.y + 0.675 - o["position"]["y"], max(0.05, math.hypot(dx, dz))))
        return math.degrees(math.atan2(dx, dz)) % 360, max(-30.0, min(60.0, pitch))

    def goto(self, who, o, line1):
        room, i = self.rooms[self.at[who]], self.idx(who)
        x0, z0, yaw0, hor0 = room.agent(i)
        ox, oz = o["position"]["x"], o["position"]["z"]
        found = fallback = None
        for cx, cz in sorted(room.cells, key=lambda c: (c[0] - ox) ** 2 + (c[1] - oz) ** 2)[:40]:
            yaw, hor = self.look_at(room, cx, cz, o)
            if not room.teleport(i, cx, cz, yaw, hor):
                continue
            fallback = fallback or (cx, cz, yaw, hor)
            cur = room.obj(o["objectId"], i)
            if cur and cur["visible"]:
                found = (cx, cz, yaw, hor)
                break
        room.teleport(i, x0, z0, yaw0, hor0)
        target = found or fallback
        if target is None:
            return False
        self.walk(who, (target[0], target[1]), line1, f"{who} moving to {o['objectType']}")
        room.teleport(i, *target)
        self.snap(who, line1, f"{who} at {o['objectType']}" + ("" if found else " (not in view from any free cell)"), hold=0.4)
        return bool(found)

    # ---------- changing room ----------
    def go(self, who, dest, line1):
        rec = {"robot": who, "verb": "Go", "object": dest, "status": "FAIL", "forced": False, "error": "", "note": ""}
        if dest not in self.rooms:
            rec.update(status="NOT_IN_SCENE", error=f"no room '{dest}' in this task")
            return rec
        src, i = self.at[who], self.idx(who)
        if src == dest:
            rec.update(status="SKIP", note=f"redundant: already in the {dest}")
            return rec
        a, b = self.rooms[src], self.rooms[dest]
        self.walk(who, a.door, line1, f"{who} walks to the door of the {src}")
        self.snap(who, line1, f"{who} leaves the {src}" + (f" carrying {self.carry[who]}" if who in self.carry else ""), hold=0.6)
        a.park(i)                                   # a held object stays in this parked hand: gone from the room
        self.at[who] = dest
        if not self.place_near(b, i, b.door):
            rec["error"] = f"no free cell at the door of the {dest}"
            return rec
        held = b.hand(i)
        want = self.carry.get(who)
        if held and held["objectType"] != want:     # leftover from an earlier visit
            b.step(action="DropHandObject", agentId=i, forceAction=True)
            b.step(action="DisableObject", objectId=held["objectId"], agentId=i)
            held = None
        why = ""
        if want and not held:
            b.step(action="CreateObject", objectType=want, agentId=i)
            if b.ok() and b.hand(i):
                rec["note"] = f"{want} re-created in the hand in the {dest} (same type, new instance)"
                held = b.hand(i)
            else:
                # AI2-THOR 2.7.2 can only create a few types (Bread, Tomato, Cup, Plate, Knife in FloorPlan214).
                # If the destination room has its own object of the type, that one stands in for the carried one.
                why = b.err() or "CreateObject put nothing in the hand"
                for o in [o for o in b.objects(i) if o["objectType"] == want and o["pickupable"]
                          and abs(o["position"]["x"] - b.cam["x"]) < 30]:
                    b.step(action="PickupObject", objectId=o["objectId"], agentId=i, forceAction=True)
                    if b.ok() and b.hand(i):
                        held = b.hand(i)
                        rec["note"] = (f"{want} cannot be created in {b.scene}; the {dest}'s own {want} "
                                       f"({o['objectId']}) is put in the hand as a stand-in")
                        break
            if not held:
                rec["error"] = f"could not bring {want} into the {dest}: {why[:80]}; no {want} of the room's own to stand in"
                self.carry.pop(who, None)
                self.snap(who, line1, f"{who} enters the {dest}", hold=0.6)
                return rec
        self.snap(who, line1, f"{who} enters the {dest}" + (f" carrying {want}" if want else ""), hold=0.8)
        rec["status"] = "OK"
        return rec

    # ---------- acting ----------
    def resolve(self, room, i, typ, opts):
        objs = [o for o in room.objects(i) if o["objectType"] == typ and not o.get("isPickedUp")] or \
               [o for o in room.objects(i) if o["objectType"] == typ]
        objs = [o for o in objs if abs(o["position"]["x"] - room.cam["x"]) < 30]      # not in a parked hand
        if not objs:
            return None, ""
        note = ""
        ax, az, _, _ = room.agent(i)
        if opts.get("where"):
            pref = [o for o in objs if any(p.split("|")[0] == opts["where"] for p in (o.get("parentReceptacles") or []))]
            if pref:
                objs = pref
            else:
                actual = sorted({p.split("|")[0] for o in objs for p in (o.get("parentReceptacles") or [])})
                note = f"plan says on {opts['where']}, actually on {', '.join(actual) or 'nothing'}"
        return min(objs, key=lambda o: (o["position"]["x"] - ax) ** 2 + (o["position"]["z"] - az) ** 2), note

    def act(self, who, verb, typ, opts, line1):
        if verb == "Go":
            return self.go(who, typ, line1)
        room, i = self.rooms[self.at[who]], self.idx(who)
        rec = {"robot": who, "verb": verb, "object": typ, "room": room.name, "status": "FAIL", "forced": False, "error": "", "note": ""}
        if opts.get("skip"):
            rec.update(status="SKIP", note=opts["skip"])
            return rec
        if verb == "Put" and who not in self.carry:
            rec["error"] = "nothing in hand"
            return rec
        if verb == "Pickup" and who in self.carry:
            rec["error"] = f"hand is full ({self.carry[who]})"
            return rec
        o, note = (None, "") if typ is None else self.resolve(room, i, typ, opts)
        if o is None:
            rec.update(status="NOT_IN_SCENE", error=f"no {typ or opts.get('named')} in the {room.name} ({room.scene})")
            return rec
        rec["note"], rec["objectId"] = note, o["objectId"]
        in_view = True if typ == "Floor" else self.goto(who, o, line1)

        def send(force):
            kw = dict(agentId=i, forceAction=force)
            if verb in ("Pickup", "Put"):
                room.step(action=verb + "Object" if verb == "Pickup" else "PutObject", objectId=o["objectId"], **kw)
            else:
                room.step(action=ACTION[verb], objectId=o["objectId"], **kw)
            return room.ok()

        if verb == "Put" and o.get("openable") and not o.get("isOpen"):
            room.step(action="OpenObject", objectId=o["objectId"], agentId=i, forceAction=not in_view)
            rec["note"] = (rec["note"] + "; " if rec["note"] else "") + f"opened {typ} first (implicit)"
            self.snap(who, line1, f"{who} opens {typ} (implicit precondition)", hold=0.5)
        done = send(False)
        if not done:
            rec["error"] = room.err()
            # forced only for stand-point problems: object not in view, or the hand pose clipping
            # ("No valid positions" counts only placement points in view; forced tries all of them
            #  and still fails when the receptacle really has no room)
            pose_problem = not in_view or any(m in rec["error"] for m in ("clip into", "No valid positions", "No valid Receptacle"))
            if pose_problem and send(True):
                done, rec["forced"] = True, True
                rec["note"] = (rec["note"] + "; " if rec["note"] else "") + f"forced after: {rec['error']}"
                rec["error"] = ""
            elif verb == "Put" and typ == "Floor":
                room.step(action="DropHandObject", agentId=i, forceAction=True)
                if room.ok():
                    done, rec["note"], rec["error"] = True, f"PutObject on Floor refused ({rec['error']}); used DropHandObject", ""
        if done:
            rec["status"] = "OK"
            if verb == "Pickup":
                self.carry[who] = typ
            if verb == "Put":
                self.carry.pop(who, None)
        return rec

    # ---------- goals ----------
    def check_goals(self):
        res = {}
        for g in self.spec["goals"]:
            room = self.rooms[g["room"]]
            objs = [o for o in room.objects(0) if abs(o["position"]["x"] - room.cam["x"]) < 30]
            if "in" in g:
                a, b = g["in"]
                rec_ids = {o["objectId"] for o in objs if o["objectType"] == b}
                inside = {x for o in objs if o["objectType"] == b for x in (o.get("receptacleObjectIds") or [])}
                val = any(o["objectType"] == a and (o["objectId"] in inside or rec_ids & set(o.get("parentReceptacles") or [])) for o in objs)
            elif "absent" in g:
                val = not any(o["objectType"] == g["absent"] for o in objs)
            elif "toggled" in g:
                typ, want = g["toggled"]
                cands = [o for o in objs if o["objectType"] == typ]
                val = bool(cands) and all(bool(o.get("isToggled")) == want for o in cands)
            else:
                raise ValueError(g)
            res[g["name"]] = bool(val)
        return res

    def run(self):
        print(f"=== {self.task} / rooms: {', '.join(f'{n}={r.scene}' for n, r in self.rooms.items())} ===")
        for s in self.spec["steps"]:
            line1 = f"[t={s['t']}] {s['robot']} {s['src']}"
            for verb, typ, opts in s["acts"]:
                rec = self.act(s["robot"], verb, typ, opts, line1)
                rec.update(t=s["t"], src=s["src"])
                self.log.append(rec)
                status = "FORCED OK" if rec["forced"] else rec["status"]
                tail = rec["error"] or rec["note"]
                print(f"  t={s['t']} {s['robot']} {verb:7s} {str(typ or opts.get('named')):13s} {status:10s} {tail}")
                self.snap(s["robot"], line1, f"action: {verb} {typ or opts.get('named')}",
                          f"{status}  {verb} {typ or opts.get('named')}" + (f"  - {tail}" if tail else ""), hold=1.4)
        goals = self.check_goals()
        counted = [r for r in self.log if r["status"] != "SKIP"]
        n_ok = sum(r["status"] == "OK" for r in counted)
        summary = {"task": self.task, "rooms": {n: r.scene for n, r in self.rooms.items()}, "ai2thor": "2.7.2",
                   "doors": {n: {"cell": list(r.door), "source": r.door_source} for n, r in self.rooms.items()},
                   "actions_tried": len(counted), "actions_ok": n_ok, "Exe": round(n_ok / len(counted), 3) if counted else 0.0,
                   "goals": goals, "GCR": round(sum(goals.values()) / len(goals), 3), "SR": float(all(goals.values())),
                   "init": self.init_log, "action_log": self.log}
        self.snap(None, f"Result: {n_ok}/{len(counted)} actions OK, goals {sum(goals.values())}/{len(goals)}",
                  "  ".join(f"{k}: {'yes' if v else 'NO'}" for k, v in goals.items()),
                  "OK all goals met" if summary["SR"] else "FAIL some goals not met", hold=3.0)
        for r in self.rooms.values():
            r.c.stop()
        with open(os.path.join(self.out, "log.json"), "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
        mp4 = os.path.join(self.out, f"{self.task}_rooms.mp4")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(self.fps), "-i",
                        os.path.join(self.frames, "f_%05d.png"), "-c:v", "libx264", "-pix_fmt", "yuv420p", mp4], check=True)
        print(f"  Exe={summary['Exe']}  GCR={summary['GCR']}  SR={summary['SR']}  goals={goals}")
        print(f"  video: {mp4}  ({self.k} frames)")
        return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", required=True, choices=list(PLANS))
    ap.add_argument("--keep-frames", action="store_true")
    args = ap.parse_args()
    h = House(args.task)
    h.run()
    if not args.keep_frames:
        shutil.rmtree(h.frames, ignore_errors=True)
