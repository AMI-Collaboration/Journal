"""Object list of a scene exactly as the original LaMMA-P reads it (PDDLUtils.get_ai2_thor_objects):
objectType and mass of every object of the freshly loaded scene. Run with a Python that has AI2-THOR.

    python dump_objects.py 15 303 414        ->  ../data/official_objects/FloorPlan<N>.json
"""
import json
import os
import sys

import ai2thor.controller

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "official_objects")
os.makedirs(OUT, exist_ok=True)
for fp in sys.argv[1:]:
    c = ai2thor.controller.Controller(scene=f"FloorPlan{fp}", width=1280, height=720, renderDepthImage=False)
    try:
        objs = [{"name": o["objectType"], "mass": o["mass"]} for o in c.last_event.metadata["objects"]]
    finally:
        c.stop()
    with open(os.path.join(OUT, f"FloorPlan{fp}.json"), "w", encoding="utf-8") as f:
        json.dump(objs, f)
    print(f"FloorPlan{fp}: {len(objs)} objects")
