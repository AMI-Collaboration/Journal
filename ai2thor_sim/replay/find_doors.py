"""Find where the real door of an iTHOR scene is and save it to doors.json (read by replay_rooms.py).

    python find_doors.py FloorPlan14 FloorPlan214 ...      # no argument: every scene used in replay_rooms.PLANS

iTHOR doors are part of the room mesh, not objects: they are missing from metadata["objects"], so
their place cannot be read directly. They do show up in the instance segmentation image under names
such as "StandardDoor1|-1.85|0|2.5" or "FP214:Door.006|...". This script looks around from several
reachable cells, takes the pixels of every door, turns them into world coordinates with the depth
image, and records for each door its centre and the reachable cell next to it.

Needs an ai2thor version with renderInstanceSegmentation / renderDepthImage (run with 5.0.0).
Scene coordinates do not depend on the ai2thor version, so the result is valid for the 2.7.2 replay.
"""
import json
import math
import os
import re
import sys

import numpy as np
from ai2thor.controller import Controller

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "doors.json")
W = H = 400
FOV = 90
MIN_PIXELS = 150
N_CELLS = 12
# a room door: "Door", "Door.006", "StandardDoor1", "StandardDoor1 (2)", with an optional "FP214:" prefix
# (not DoorFrame, ShowerDoor, StoveTopDoor, cabinet or fridge doors)
DOOR_NAME = re.compile(r"^(?:FP\d+:)?(?:Standard)?Door[\d.]*(?: \(\d+\))?$")


def find(c, scene):
    c.reset(scene=scene, width=W, height=H, fieldOfView=FOV, snapToGrid=False,
            renderInstanceSegmentation=True, renderDepthImage=True)
    cells = c.step(action="GetReachablePositions").metadata["actionReturn"]
    y = cells[0]["y"]
    ordered = sorted(cells, key=lambda p: (p["x"], p["z"]))
    picks = [ordered[int(k * (len(ordered) - 1) / (N_CELLS - 1))] for k in range(N_CELLS)]
    f = (W / 2) / math.tan(math.radians(FOV / 2))
    points = {}
    for p in picks:
        for rot in (0, 90, 180, 270):
            c.step(action="Teleport", position=dict(x=p["x"], y=y, z=p["z"]), rotation=dict(x=0, y=rot, z=0),
                   horizon=0, forceAction=True)
            ev = c.step(action="Pass")
            seg, dep = ev.instance_segmentation_frame, ev.depth_frame
            for col, oid in ev.color_to_object_id.items():
                if not DOOR_NAME.match(oid.split("|")[0]):
                    continue
                vs, us = np.nonzero(np.all(seg == np.array(col, dtype=np.uint8), axis=2))
                if len(vs) < MIN_PIXELS:
                    continue
                d = dep[vs, us]
                xc = (us - W / 2) / f * d
                r = math.radians(rot)
                points.setdefault(oid, []).append(np.stack([p["x"] + xc * math.cos(r) + d * math.sin(r),
                                                            p["z"] - xc * math.sin(r) + d * math.cos(r)], 1))
    doors = []
    for oid, arrs in sorted(points.items()):
        a = np.concatenate(arrs)
        lo, hi = np.percentile(a, 2, axis=0), np.percentile(a, 98, axis=0)
        cx, cz = (lo + hi) / 2
        cell = min(cells, key=lambda q: (q["x"] - cx) ** 2 + (q["z"] - cz) ** 2)
        doors.append({"name": oid, "center": [round(float(cx), 2), round(float(cz), 2)],
                      "cell": [round(cell["x"], 2), round(cell["z"], 2)],
                      "cell_distance": round(math.hypot(cell["x"] - cx, cell["z"] - cz), 2), "pixels": int(len(a))})
    doors.sort(key=lambda d: (d["cell_distance"], d["name"]))  # first = the door a robot can stand closest to
    return doors


def main(scenes):
    if not scenes:
        sys.path.insert(0, HERE)
        from replay_rooms import PLANS
        scenes = sorted({r["scene"] for p in PLANS.values() for r in p["rooms"].values()})
    saved = json.load(open(OUT, encoding="utf-8")) if os.path.exists(OUT) else {}
    c = Controller(scene=scenes[0], width=W, height=H)
    try:
        for s in scenes:
            saved[s] = find(c, s)
            print(s, json.dumps(saved[s]))
    finally:
        c.stop()
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(dict(sorted(saved.items())), fh, indent=1)
    print("wrote", OUT)


if __name__ == "__main__":
    main(sys.argv[1:])
