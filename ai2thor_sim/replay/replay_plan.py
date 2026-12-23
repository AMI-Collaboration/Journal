"""Replay a hand-translated CDA Joint Plan in AI2-THOR with one simulated agent per robot, and
record it as a video (top view + the acting robot's camera + the plan sentence and its outcome).

    ~/miniconda3/bin/python replay_plan.py --task mat_compound
    ~/miniconda3/bin/python replay_plan.py --task all

Output: ai2thor_sim/screenshot/replay/<task>_cda/{<task>_cda.mp4, log.json}
(the screenshot/ folder is git-ignored; the recorded runs were added with `git add -f`)

What is and is not simulated (written for ai2thor 2.7.2, the version installed here):
  * Robots start at the poses of the photos the planner saw (the task's *_positions.json).
  * Moving: this version has no navigation expert, so a robot is teleported cell by cell along a
    shortest path over the reachable grid. Collisions with the scene are respected, walking is not.
  * Acting: tried first as a normal action from where the robot stands. Only when the object is
    not in view from any stand point found is it retried with forceAction, logged as "forced".
  * Robot types (Gripper / Mobile_Light / Mobile_Heavy) are NOT enforced: every agent is the same
    default iTHOR agent, so reach, mobility and payload limits are not checked.
  * Steps run one after another in plan order; steps of the same t are not truly simultaneous.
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
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
OUT_ROOT = os.path.join(os.path.dirname(HERE), "screenshot", "replay")
sys.path.insert(0, HERE)
from plans import PLANS  # noqa: E402

W, H, BAR = 640, 480, 96
GRID = 0.25
CEILING_GAP = 0.15
COLORS = [(230, 60, 60), (50, 120, 240), (40, 170, 80), (240, 160, 30), (160, 80, 200), (60, 190, 200)]
ACTION = {"ToggleOn": "ToggleObjectOn", "ToggleOff": "ToggleObjectOff", "Open": "OpenObject",
          "Close": "CloseObject", "Slice": "SliceObject", "Break": "BreakObject"}


def font(size):
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
              "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"):
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


F_BIG, F_SMALL = font(18), font(14)


class Replay:
    def __init__(self, task, fps=8):
        self.task, self.spec, self.fps = task, PLANS[task], fps
        self.robots = sorted({s["robot"] for s in self.spec["steps"]})
        with open(os.path.join(REPO, self.spec["positions"]), encoding="utf-8-sig") as f:
            pos = json.load(f)
        self.start = {}
        for v in pos.values():
            self.start.setdefault(v["robot_label"], v)
        self.labels = sorted(self.start)                       # every robot of the task, R1..Rn
        self.n = len(self.labels)
        self.out = os.path.join(OUT_ROOT, f"{task}_cda")
        self.frames = os.path.join(self.out, "frames")
        shutil.rmtree(self.out, ignore_errors=True)
        os.makedirs(self.frames)
        self.k = 0
        self.held = {}
        self.log = []
        self.c = Controller(scene=self.spec["scene"], agentCount=self.n, width=W, height=H, snapToGrid=False)
        # Top view: an orthographic camera just under the ceiling (2.7.2 has no map-view helper,
        # and from above the ceiling hides the room).
        b = self.c.last_event.metadata["sceneBounds"]
        size = max(b["size"]["z"] / 2, b["size"]["x"] / 2 / (W / H)) * 1.05
        self.cam = {"position": dict(x=b["center"]["x"], y=b["center"]["y"] + b["size"]["y"] / 2 - CEILING_GAP,
                                     z=b["center"]["z"]), "orthographicSize": size}
        self.c.step(action="AddThirdPartyCamera", position=self.cam["position"], rotation=dict(x=90, y=0, z=0),
                    fieldOfView=60, orthographic=True, orthographicSize=size)
        ev = self.c.step(action="GetReachablePositions", agentId=0)
        cells = ev.metadata.get("actionReturn") or ev.metadata.get("reachablePositions")
        self.y = cells[0]["y"]
        self.cells = {(round(p["x"], 2), round(p["z"], 2)) for p in cells}
        for i, lab in enumerate(self.labels):
            s = self.start[lab]
            ok = self.teleport(i, s["position"]["x"], s["position"]["z"], s["rotation"]["y"], s["cameraHorizon"])
            if not ok:                                           # the photo was taken there, so the pose is valid
                why = self.err()
                self.step(action="TeleportFull", agentId=i, x=s["position"]["x"], y=self.y, z=s["position"]["z"],
                          rotation=dict(x=0, y=s["rotation"]["y"], z=0), horizon=s["cameraHorizon"], forceAction=True)
                print(f"  ! {lab} photo pose reported a collision ({why}); placed with forceAction: {self.ok()}")
        self.snap("start", f"Task: {self.spec['task']}", "", hold=2.0)

    # ---------- simulator helpers ----------
    def step(self, **kw):
        try:
            return self.c.step(**kw)
        except ValueError as e:                 # 2.7.2 raises on an invalid action name
            self._exc = str(e)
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

    def teleport(self, i, x, z, yaw, horizon):
        self.step(action="TeleportFull", agentId=i, x=x, y=self.y, z=z,
                  rotation=dict(x=0, y=yaw, z=0), horizon=horizon)
        return self.ok()

    # ---------- recording ----------
    def to_px(self, x, z):
        ortho = self.cam.get("orthographicSize", 3.0)
        cx, cz = self.cam["position"]["x"], self.cam["position"]["z"]
        return (W / 2 + (x - cx) / (ortho * W / H) * W / 2, H / 2 - (z - cz) / ortho * H / 2)

    def snap(self, who, line1, line2, status=None, hold=0.0):
        ev = self.c.last_event
        i = self.labels.index(who) if who in self.labels else 0
        top = Image.fromarray(ev.events[0].third_party_camera_frames[0]).convert("RGB").resize((W, H))
        ego = Image.fromarray(ev.events[i].frame).convert("RGB")
        img = Image.new("RGB", (2 * W, H + BAR), (18, 18, 22))
        img.paste(top, (0, 0))
        img.paste(ego, (W, 0))
        d = ImageDraw.Draw(img)
        for j, lab in enumerate(self.labels):
            x, z, _, _ = self.agent(j)
            px, py = self.to_px(x, z)
            r = 11 if lab == who else 8
            d.ellipse([px - r, py - r, px + r, py + r], fill=COLORS[j % len(COLORS)], outline=(255, 255, 255), width=2)
            d.text((px + r + 2, py - 9), lab, font=F_SMALL, fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))
        d.text((8, 6), "top view", font=F_SMALL, fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))
        if who in self.labels:
            d.text((W + 8, 6), f"{who} camera", font=F_SMALL, fill=COLORS[i % len(COLORS)], stroke_width=2, stroke_fill=(0, 0, 0))
        d.text((10, H + 8), line1[:140], font=F_BIG, fill=(240, 240, 240))
        d.text((10, H + 36), line2[:170], font=F_SMALL, fill=(180, 180, 190))
        if status:
            col = {"OK": (70, 200, 110), "FORCED": (240, 190, 60), "SKIP": (150, 150, 160)}.get(status.split()[0], (240, 80, 80))
            d.text((10, H + 62), status[:170], font=F_BIG, fill=col)
        for _ in range(max(1, int(round(hold * self.fps)))):
            img.save(os.path.join(self.frames, f"f_{self.k:05d}.png"))
            self.k += 1

    # ---------- object choice ----------
    def resolve(self, i, typ, opts):
        """-> (object or None, note). Instance choice: near-anchor, then the plan's 'where' hint, then closest."""
        objs = [o for o in self.objects(i) if o["objectType"] == typ]
        if not objs:
            return None, ""
        note = ""
        ax, az, _, _ = self.agent(i)

        def d2(o, x, z):
            return (o["position"]["x"] - x) ** 2 + (o["position"]["z"] - z) ** 2

        if opts.get("near"):
            anchors = [o for o in self.objects(i) if o["objectType"] == opts["near"]]
            if anchors:
                return min(objs, key=lambda o: min(d2(o, a["position"]["x"], a["position"]["z"]) for a in anchors)), note
        if opts.get("where"):
            pref = [o for o in objs if any(p.split("|")[0] == opts["where"] for p in (o.get("parentReceptacles") or []))]
            if pref:
                objs = pref
            else:
                actual = sorted({p.split("|")[0] for o in objs for p in (o.get("parentReceptacles") or [])})
                note = f"plan says on {opts['where']}, actually on {', '.join(actual) or 'nothing'}"
        return min(objs, key=lambda o: d2(o, ax, az)), note

    # ---------- moving ----------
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

    def look_at(self, x, z, o):
        dx, dz = o["position"]["x"] - x, o["position"]["z"] - z
        yaw = math.degrees(math.atan2(dx, dz)) % 360
        pitch = math.degrees(math.atan2(self.y + 0.675 - o["position"]["y"], max(0.05, math.hypot(dx, dz))))
        return yaw, max(-30.0, min(60.0, pitch))

    def stand_point(self, i, o):
        """Try reachable cells from the closest outwards; return the first from which the object is in view."""
        x0, z0, yaw0, hor0 = self.agent(i)
        ox, oz = o["position"]["x"], o["position"]["z"]
        cand = sorted(self.cells, key=lambda c: (c[0] - ox) ** 2 + (c[1] - oz) ** 2)[:40]
        found, fallback = None, None
        for cx, cz in cand:
            yaw, hor = self.look_at(cx, cz, o)
            if not self.teleport(i, cx, cz, yaw, hor):
                continue                                         # cell taken by another robot
            fallback = fallback or (cx, cz, yaw, hor)
            cur = self.obj(o["objectId"], i)
            if cur and cur["visible"]:
                found = (cx, cz, yaw, hor)
                break
        self.teleport(i, x0, z0, yaw0, hor0)
        return found or fallback, bool(found)

    def goto(self, i, who, o, line1):
        target, in_view = self.stand_point(i, o)
        if target is None:
            return False
        x0, z0, _, _ = self.agent(i)
        route = self.path(self.nearest_cell(x0, z0), (target[0], target[1])) or []
        for (px, pz), (qx, qz) in zip(route, route[1:]):
            yaw = math.degrees(math.atan2(qx - px, qz - pz)) % 360
            if self.teleport(i, qx, qz, yaw, 20):
                self.snap(who, line1, f"{who} moving to {o['objectType']}")
        self.teleport(i, *target)
        self.snap(who, line1, f"{who} at {o['objectType']}" + ("" if in_view else " (not in view from any free cell)"), hold=0.4)
        return in_view

    # ---------- one translated action ----------
    def act(self, who, verb, typ, opts, line1):
        i = self.labels.index(who)
        rec = {"robot": who, "verb": verb, "object": typ, "status": "FAIL", "forced": False, "error": "", "note": ""}
        if opts.get("skip"):
            rec.update(status="SKIP", note="redundant: " + opts["skip"])
            return rec
        if typ is None:
            rec.update(status="NOT_IN_SCENE", error=f"no '{opts.get('named', '?')}' object type in {self.spec['scene']}")
            return rec
        if verb == "Put" and who not in self.held:
            rec["error"] = "nothing in hand"
            return rec
        o, note = self.resolve(i, typ, opts)
        if o is None:
            rec.update(status="NOT_IN_SCENE", error=f"no {typ} in {self.spec['scene']}")
            return rec
        rec["note"], rec["objectId"] = note, o["objectId"]
        holder = next((r for r, oid in self.held.items() if oid == o["objectId"]), None)
        if verb == "Pickup" and holder:
            rec["error"] = f"{typ} is already held by {holder}"
            return rec
        if verb == "Pickup" and who in self.held:
            rec["error"] = f"hand is full ({self.held[who].split('|')[0]})"
            return rec
        in_view = True if typ == "Floor" else self.goto(i, who, o, line1)

        def send(force):
            kw = dict(agentId=i, forceAction=force)
            if verb == "Pickup":
                self.step(action="PickupObject", objectId=o["objectId"], **kw)
            elif verb == "Put":
                self.step(action="PutObject", objectId=o["objectId"], **kw)   # 2.7.2: objectId = receptacle
            else:
                self.step(action=ACTION[verb], objectId=o["objectId"], **kw)
            return self.ok()

        if verb == "Put" and o.get("openable") and not o.get("isOpen"):
            self.step(action="OpenObject", objectId=o["objectId"], agentId=i, forceAction=not in_view)
            rec["note"] = (rec["note"] + "; " if rec["note"] else "") + \
                f"opened {typ} first (implicit{'' if self.ok() else ', FAILED: ' + self.err()})"
            self.snap(who, line1, f"{who} opens {typ} (implicit precondition)", hold=0.5)
        done = send(False)
        if not done:
            rec["error"] = self.err()
            if not in_view and send(True):                       # only a stand-point problem is forced
                done, rec["forced"] = True, True
            elif verb == "Put" and typ == "Floor":
                # PutObject needs a free placement point on the receptacle in view; for the floor
                # that is a simulator limit, not a plan fault, so "put down on the floor" = drop.
                self.step(action="DropHandObject", agentId=i, forceAction=True)
                if self.ok():
                    done = True
                    rec["note"] = f"PutObject on Floor refused ({rec['error']}); used DropHandObject"
                    rec["error"] = ""
        if done:
            rec["status"] = "OK"
            if verb == "Pickup":
                self.held[who] = o["objectId"]
            if verb == "Put":
                self.held.pop(who, None)
        return rec

    # ---------- goals ----------
    def check_goals(self):
        objs = self.objects(0)
        res = {}
        for g in self.spec["goals"]:
            if "in" in g:
                a, b = g["in"]
                rec_ids = {o["objectId"] for o in objs if o["objectType"] == b}
                inside = {x for o in objs if o["objectType"] == b for x in (o.get("receptacleObjectIds") or [])}
                val = any(o["objectType"] == a and (o["objectId"] in inside or rec_ids & set(o.get("parentReceptacles") or []))
                          for o in objs)
            elif "toggled" in g:
                typ, want = g["toggled"]
                cands = [o for o in objs if o["objectType"] == typ]
                anchors = [o for o in objs if o["objectType"] == g.get("near")]
                if anchors and cands:
                    cands = [min(cands, key=lambda o: min((o["position"]["x"] - a["position"]["x"]) ** 2 +
                                                           (o["position"]["z"] - a["position"]["z"]) ** 2 for a in anchors))]
                val = bool(cands) and all(bool(o.get("isToggled")) == want for o in cands)
            elif "empty" in g:
                cands = [o for o in objs if o["objectType"] == g["empty"]]
                left = [x.split("|")[0] for o in cands for x in (o.get("receptacleObjectIds") or [])]
                val = bool(cands) and not left
                if left:
                    res[g["name"] + " (still on it)"] = sorted(left)
            else:
                raise ValueError(g)
            res[g["name"]] = bool(val)
        return res

    # ---------- run ----------
    def run(self):
        print(f"=== {self.task} / cda  ({self.spec['scene']}, {self.n} robots) ===")
        for s in self.spec["steps"]:
            line1 = f"[t={s['t']}] {s['robot']} {s['src']}"
            for verb, typ, opts in s["acts"]:
                rec = self.act(s["robot"], verb, typ, opts, line1)
                rec.update(t=s["t"], src=s["src"])
                self.log.append(rec)
                status = "FORCED OK (not in view)" if rec["forced"] else rec["status"]
                tail = rec["error"] or rec["note"]
                shown = f"{status}  {verb} {typ or opts.get('named')}" + (f"  - {tail}" if tail else "")
                print(f"  t={s['t']} {s['robot']} {verb:9s} {str(typ or opts.get('named')):13s} {status:24s} {tail}")
                self.snap(s["robot"], line1, f"action: {verb} {typ or opts.get('named')}", shown, hold=1.4)
        goals = self.check_goals()
        flags = {k: v for k, v in goals.items() if isinstance(v, bool)}
        counted = [r for r in self.log if r["status"] != "SKIP"]
        n_ok = sum(r["status"] == "OK" for r in counted)
        summary = {
            "task": self.task, "method": "cda", "scene": self.spec["scene"], "task_text": self.spec["task"],
            "ai2thor": "2.7.2", "robots": self.labels,
            "actions_tried": len(counted), "actions_ok": n_ok, "actions_forced": sum(r["forced"] for r in counted),
            "skipped_redundant": len(self.log) - len(counted),
            "Exe": round(n_ok / len(counted), 3) if counted else 0.0,
            "goals": goals, "GCR": round(sum(flags.values()) / len(flags), 3), "SR": float(all(flags.values())),
            "action_log": self.log,
        }
        line = "  ".join(f"{k}: {'yes' if v else 'NO'}" for k, v in flags.items())
        self.snap("end", f"Result: {n_ok}/{len(counted)} actions OK, goals {sum(flags.values())}/{len(flags)}", line,
                  "OK all goals met" if summary["SR"] else "FAIL some goals not met", hold=3.0)
        self.c.stop()
        with open(os.path.join(self.out, "log.json"), "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
        mp4 = os.path.join(self.out, f"{self.task}_cda.mp4")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(self.fps), "-i",
                        os.path.join(self.frames, "f_%05d.png"), "-c:v", "libx264", "-pix_fmt", "yuv420p", mp4], check=True)
        print(f"  Exe={summary['Exe']}  GCR={summary['GCR']}  SR={summary['SR']}  goals={goals}")
        print(f"  video: {mp4}  ({self.k} frames)")
        return summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", required=True, help="a key of plans.PLANS, or 'all'")
    ap.add_argument("--keep-frames", action="store_true")
    args = ap.parse_args()
    tasks = list(PLANS) if args.task == "all" else [args.task]
    rows = []
    for t in tasks:
        r = Replay(t)
        rows.append(r.run())
        if not args.keep_frames:
            shutil.rmtree(r.frames, ignore_errors=True)
    if len(rows) > 1:
        with open(os.path.join(OUT_ROOT, "summary.json"), "w", encoding="utf-8") as f:
            json.dump([{k: v for k, v in r.items() if k != "action_log"} for r in rows], f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
