"""Keyframe figure for the CDA plan of task5_abstract, 4 robots, run1.

    ~/miniconda3/bin/python keyframes_task5.py            # replay in AI2-THOR 2.7.2 + compose
    ~/miniconda3/bin/python keyframes_task5.py --compose  # only redraw the figure from saved frames

Plan source: Collaborate-Dont-Assign/experiment/results/final/run1/4robot/abstract/task5/ours_cda.json
             -> raw_result.joint_plan_text (each step keeps its sentence in "src").
Output:      docs/assets/keyframes/task5_abstract_n4_run1/
               keyframes.png        the figure
               frames/k*_<room>.png clean top views (no overlay) at the end of every time step
               meta.json            robot / object positions per keyframe, action log

The replay is replay_rooms.House (one simulator per room, see its docstring for the limits).
Choices made here because the plan sentence leaves them open (all of them are in meta.json):
  * "glass"   -> Cup on the counter (FloorPlan18 has no object called glass)
  * "snacks"  -> Bread. The plan names no concrete object. A simulated robot holds one object, so of
                 R3's "the snacks and the drinks" only the bread is carried; the "drinks" are NOT replayed
                 (a second trip with the Mug was tried: AI2-THOR 2.7.2 cannot create a Mug in FloorPlan218).
  * Top views are taken with ToggleMapView (ceiling hidden) by a second orthographic camera fitted to
    the walkable area; the view is switched back before the replay goes on.
  * "Dim the lights" -> the ceiling light (LightSwitch) is switched off, the lamps stay on.
  * "Arrange the cushions on the sofa" -> pick up the Pillow and put it back on the Sofa.
  * PASS / RECEIVE -> R1 puts the cup on the counter, R4 picks it up (no hand-to-hand action in 2.7.2).
  * "in the living room" as a put-down place -> the coffee table.
  * FloorPlan218 has no door mesh that find_doors.py can see: robots enter at the agent spawn point.
  * R1 is a fixed Gripper in the task; the replay lets it step to the counter (as in replay_rooms).
"""
import argparse
import json
import os
import shutil
import sys

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
OUT = os.path.join(REPO, "docs", "assets", "keyframes", "task5_abstract_n4_run1")
sys.path.insert(0, HERE)

ABS = "Collaborate-Dont-Assign/experiment/image/downscale/abstract/task5/n_4"
TASK = "task5_abstract_n4_run1"
PLAN = {
    "task": "task5_abstract (4 robots, run1): movie in 10 min, TV is off - make the living room cozy and dim, snacks and drinks ready",
    "rooms": {"kitchen": {"scene": "FloorPlan18", "positions": f"{ABS}/task5_abstract_FP18_positions.json"},
              "living room": {"scene": "FloorPlan218", "positions": f"{ABS}/task5_abstract_FP218_positions.json"},
              "bathroom": {"scene": "FloorPlan418", "positions": f"{ABS}/task5_abstract_FP418_positions.json"},
              "bedroom": {"scene": "FloorPlan307", "positions": f"{ABS}/task5_abstract_FP307_positions.json"}},
    "robots": {"R1": "kitchen", "R2": "living room", "R3": "bathroom", "R4": "bedroom"},
    "steps": [
        {"t": 0, "robot": "R1", "src": "[LOCAL] Pick up the glass on the counter.",
         "acts": [("Pickup", "Cup", {"where": "CounterTop"})]},
        {"t": 0, "robot": "R2", "src": "[LOCAL] Turn on the TV on the sofa.", "acts": [("ToggleOn", "Television", {})]},
        {"t": 0, "robot": "R3", "src": "[LOCAL] Move to the kitchen.", "acts": [("Go", "kitchen", {})]},
        {"t": 0, "robot": "R4", "src": "[LOCAL] Move to the kitchen.", "acts": [("Go", "kitchen", {})]},
        {"t": 1, "robot": "R1", "src": "[LOCAL] Fill the glass with water on the counter.", "acts": [("Fill", "Cup", {})]},
        {"t": 1, "robot": "R2", "src": "[LOCAL] Dim the lights in the living room.", "acts": [("ToggleOff", "LightSwitch", {})]},
        {"t": 1, "robot": "R3", "src": "[LOCAL] Pick up the snacks and the drinks in the kitchen. (trip 1: bread)",
         "acts": [("Pickup", "Bread", {})]},
        {"t": 2, "robot": "R1", "src": "[PASS] Give the glass to R4.", "acts": [("Put", "CounterTop", {})]},
        {"t": 2, "robot": "R2", "src": "[LOCAL] Arrange the cushions on the sofa.",
         "acts": [("Pickup", "Pillow", {}), ("Put", "Sofa", {})]},
        {"t": 2, "robot": "R4", "src": "[RECEIVE] Receive the glass from R1.", "acts": [("Pickup", "Cup", {})]},
        {"t": 3, "robot": "R2", "src": "[ASK_HELP] Ask R3 to bring the snacks and the drinks to the living room.",
         "acts": [("Ask", None, {"named": "R3", "skip": "a message, no physical action"})]},
        {"t": 3, "robot": "R3", "src": "[HELP] Bring the snacks and the drinks for R2 to the living room. (trip 1: bread)",
         "acts": [("Go", "living room", {})]},
        {"t": 3, "robot": "R4", "src": "[HELP] Bring the glass for R1 to the living room.", "acts": [("Go", "living room", {})]},
        {"t": 4, "robot": "R3", "src": "[LOCAL] Put down the snacks and the drinks in the living room. (bread only)",
         "acts": [("Put", "CoffeeTable", {})]},
        {"t": 4, "robot": "R4", "src": "[LOCAL] Put down the glass in the living room.", "acts": [("Put", "CoffeeTable", {})]},
    ],
    "goals": [{"name": "TV on", "toggled": ["Television", True], "room": "living room"},
              {"name": "ceiling light off", "toggled": ["LightSwitch", False], "room": "living room"},
              {"name": "bread in the living room", "in": ["Bread", "CoffeeTable"], "room": "living room"},
              {"name": "cup in the living room", "in": ["Cup", "CoffeeTable"], "room": "living room"}],
}

# figure captions: what each column shows (written from the plan sentences above)
CAPTIONS = {
    0: {"kitchen": ["R1: pick up the glass", "R3, R4: move to the kitchen"], "living room": ["R2: turn on the TV"]},
    1: {"kitchen": ["R1: fill the glass with water", "R3: pick up the snacks"], "living room": ["R2: dim the lights"]},
    2: {"kitchen": ["R1: give the glass to R4", "R4: receive the glass"], "living room": ["R2: arrange the cushions"]},
    3: {"kitchen": ["R3, R4: leave for the living room"], "living room": ["R3: bring the snacks", "R4: bring the glass"]},
    4: {"kitchen": [], "living room": ["R3: put down the snacks", "R4: put down the glass"]},
}


# ------------------------------------------------------------------ replay
def replay():
    import replay_rooms as rr
    rr.W, rr.H = 960, 720
    rr.PLANS[TASK] = PLAN

    class Keyframes(rr.House):
        def act(self, who, verb, typ, opts, line1):
            if verb != "Fill":
                return super().act(who, verb, typ, opts, line1)
            room, i = self.rooms[self.at[who]], self.idx(who)
            rec = {"robot": who, "verb": verb, "object": typ, "room": room.name, "status": "FAIL", "forced": False, "error": "", "note": ""}
            held = room.hand(i)
            if not held or held["objectType"] != typ:
                rec["error"] = f"no {typ} in hand"
                return rec
            rec["objectId"] = held["objectId"]
            room.step(action="FillObjectWithLiquid", objectId=held["objectId"], fillLiquid="water", agentId=i, forceAction=True)
            if room.ok():
                rec.update(status="OK", note="FillObjectWithLiquid water (no faucet step in the plan)")
            else:
                rec["error"] = room.err()
            return rec

        def capture(self, k):
            shot = {"k": k, "rooms": {}}
            for name, room in self.rooms.items():
                room.step(action="ToggleMapView", agentId=0)
                img = Image.fromarray(room.c.last_event.events[0].third_party_camera_frames[-1]).convert("RGB")
                room.step(action="ToggleMapView", agentId=0)
                fn = f"k{k}_{name.replace(' ', '_')}.png"
                img.save(os.path.join(OUT, "frames", fn))
                half_w = room.size2 * rr.W / rr.H

                def uv(x, z, room=room, half_w=half_w):
                    return [round(0.5 + (x - room.cam2["x"]) / half_w / 2, 4), round(0.5 - (z - room.cam2["z"]) / room.size2 / 2, 4)]
                robots = {lab: uv(*room.agent(j)[:2]) for j, lab in enumerate(self.labels) if self.at[lab] == name}
                objs = {o["objectId"]: {"type": o["objectType"], "uv": uv(o["position"]["x"], o["position"]["z"]),
                                        "held": bool(o.get("isPickedUp")), "toggled": bool(o.get("isToggled"))}
                        for o in room.objects(0) if abs(o["position"]["x"] - room.cam["x"]) < 30}
                shot["rooms"][name] = {"file": fn, "scene": room.scene, "robots": robots, "objects": objs,
                                       "m_per_width": 2 * half_w, "carry": {r: self.carry[r] for r in robots if r in self.carry}}
            return shot

        def run_keyframes(self):
            shots = [self.capture(0)]
            for t in sorted({s["t"] for s in self.spec["steps"]}):
                for s in [s for s in self.spec["steps"] if s["t"] == t]:
                    line1 = f"[t={s['t']}] {s['robot']} {s['src']}"
                    for verb, typ, opts in s["acts"]:
                        rec = self.act(s["robot"], verb, typ, opts, line1)
                        rec.update(t=s["t"], src=s["src"])
                        self.log.append(rec)
                        status = "FORCED OK" if rec["forced"] else rec["status"]
                        tail = rec["error"] or rec["note"]
                        print(f"  t={s['t']} {s['robot']} {verb:9s} {str(typ or opts.get('named')):13s} {status:10s} {tail}")
                        self.snap(s["robot"], line1, f"action: {verb} {typ or opts.get('named')}",
                                  f"{status}  {verb} {typ or opts.get('named')}" + (f"  - {tail}" if tail else ""), hold=1.4)
                shots.append(self.capture(t + 1))
            goals = self.check_goals()
            counted = [r for r in self.log if r["status"] != "SKIP"]
            n_ok = sum(r["status"] == "OK" for r in counted)
            for r in self.rooms.values():
                r.c.stop()
            return {"task": TASK, "ai2thor": "2.7.2", "rooms": {n: r.scene for n, r in self.rooms.items()},
                    "doors": {n: {"cell": list(r.door), "source": r.door_source} for n, r in self.rooms.items()},
                    "actions_tried": len(counted), "actions_ok": n_ok, "goals": goals,
                    "action_log": self.log, "keyframes": shots}

    shutil.rmtree(OUT, ignore_errors=True)
    os.makedirs(os.path.join(OUT, "frames"))
    h = Keyframes(TASK)
    for room in h.rooms.values():
        xs, zs = [c[0] for c in room.cells], [c[1] for c in room.cells]
        room.size2 = max((max(zs) - min(zs)) / 2 + 1.0, ((max(xs) - min(xs)) / 2 + 1.0) / (rr.W / rr.H))
        room.cam2 = dict(x=(min(xs) + max(xs)) / 2, y=room.cam["y"] + 1.5, z=(min(zs) + max(zs)) / 2)
        room.step(action="AddThirdPartyCamera", position=room.cam2, rotation=dict(x=90, y=0, z=0),
                  fieldOfView=60, orthographic=True, orthographicSize=room.size2)
    meta = h.run_keyframes()
    shutil.rmtree(h.out, ignore_errors=True)          # the video frames of replay_rooms are not kept
    with open(os.path.join(OUT, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    print(f"  actions OK {meta['actions_ok']}/{meta['actions_tried']}  goals {meta['goals']}")


# ------------------------------------------------------------------ figure
YELLOW, BLUE = (255, 235, 59), (40, 90, 230)


def compose():
    from replay_plan import font
    meta = json.load(open(os.path.join(OUT, "meta.json"), encoding="utf-8"))
    shots = meta["keyframes"]
    TW, TH, GAP, PAD = 640, 480, 10, 16
    f_time, f_cap, f_num, f_room = font(26), font(22), font(20), font(20)

    # objects acted on at time t -> blue box in the frame before it (keyframe index t)
    targets = {}
    for r in meta["action_log"]:
        if r.get("objectId") and r["status"] == "OK":
            targets.setdefault(r["t"], []).append((r["room"], r["objectId"]))

    def tile(k, name, time_label=None, caption=(), small=False):
        rm = shots[k]["rooms"][name]
        img = Image.open(os.path.join(OUT, "frames", rm["file"])).convert("RGB").resize((TW, TH), Image.LANCZOS)
        d = ImageDraw.Draw(img)
        ppm = TW / rm["m_per_width"]
        for room, oid in targets.get(k, []):                       # manipulated next
            o = rm["objects"].get(oid) if room == name else None
            if o and not o["held"]:
                x, y, r = o["uv"][0] * TW, o["uv"][1] * TH, max(16, 0.22 * ppm)
                d.rectangle([x - r, y - r, x + r, y + r], outline=BLUE, width=4)
        half = 0.33 * ppm
        groups = []                                                # robots standing on (nearly) the same cell share a box
        for lab, (u, v) in sorted(rm["robots"].items()):
            g = next((g for g in groups if abs(g[1] - u * TW) < half and abs(g[2] - v * TH) < half), None)
            if g:
                g[0].append(lab[1:])
            else:
                groups.append([[lab[1:]], u * TW, v * TH])
        for labs, x, y in groups:
            txt = ",".join(labs)
            d.rectangle([x - half, y - half, x + half, y + half], outline=YELLOW, width=3)
            d.rectangle([x - half, y - half - 24, x - half + 10 + d.textlength(txt, font=f_num), y - half], fill=YELLOW)
            d.text((x - half + 5, y - half - 24), txt, font=f_num, fill=(0, 0, 0))
        kw = dict(fill=(255, 255, 255), stroke_width=3, stroke_fill=(0, 0, 0))
        if time_label:
            d.text((10, 8), time_label, font=f_time, **kw)
        d.text((TW - 10 - d.textlength(name, font=f_room), 8), name, font=f_room, **kw)
        for n, line in enumerate(caption):
            d.text((10, TH - 12 - 28 * (len(caption) - n)), line, font=f_cap, **kw)
        return img.resize((TW // 2 - GAP // 2, TH // 2 - GAP // 2), Image.LANCZOS) if small else img

    cols = len(shots)                                              # initial + one per time step
    fig = Image.new("RGB", (PAD * 2 + cols * TW + (cols - 1) * GAP, PAD * 2 + 2 * TH + GAP), (255, 255, 255))
    # column 0: the four rooms at the start
    names = list(shots[0]["rooms"])
    for row, name in enumerate(["kitchen", "living room"]):
        fig.paste(tile(0, name, "Initial position"), (PAD, PAD + row * (TH + GAP)))
    for k in range(1, cols):
        t = k - 1
        for row, name in enumerate(["kitchen", "living room"]):
            fig.paste(tile(k, name, f"Time: t={t}", CAPTIONS.get(t, {}).get(name, ())),
                      (PAD + k * (TW + GAP), PAD + row * (TH + GAP)))
    fig.save(os.path.join(OUT, "keyframes.png"))
    # the two rooms that only matter at the start, as a separate strip
    strip = Image.new("RGB", (PAD * 2 + 4 * TW + 3 * GAP, PAD * 2 + TH), (255, 255, 255))
    for n, name in enumerate(names):
        strip.paste(tile(0, name, "Initial position"), (PAD + n * (TW + GAP), PAD))
    strip.save(os.path.join(OUT, "initial_all_rooms.png"))
    print("wrote", os.path.join(OUT, "keyframes.png"), fig.size)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--compose", action="store_true")
    a = ap.parse_args()
    if not a.compose:
        replay()
    compose()
