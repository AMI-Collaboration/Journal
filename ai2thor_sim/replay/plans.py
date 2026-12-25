"""Hand-translated CDA Joint Plans for the MAT-THOR replay (replay_plan.py).

Source of every plan: origin/main
  Collaborate-Dont-Assign/experiment/results/final/run1/4robot/matthor/<task>/ours_cda.json  (the videos of
  mat_compound, mat_compound_2 and mat_compound_3 replay the first plans (2026-12-22), which the reruns of 2026-12-23 replaced)
  -> raw_result.joint_plan_text
Each step keeps the original sentence in "src"; "acts" is its translation to simulator actions.
Nothing is added to make a plan succeed. The only liberties taken, all recorded in the log:
  * a batched step ("pick up A and B" / "put down A and B") is expanded to one carry trip per
    object, because a simulated agent holds one object at a time;
  * a closed receptacle is opened before a Put (implicit low-level precondition);
  * a "bring X to <room>" step whose object is already in that room is marked "skip".
An object type of None means the plan names something that has no object type in the scene.

act = (verb, objectType, options)
  verb: Pickup | Put | ToggleOn | ToggleOff | Open | Close | Slice | Break
  options: where = receptacle type the plan says the object is on (soft hint, mismatch is logged)
           near  = pick the instance closest to an object of this type (e.g. the sink's faucet)
           skip  = reason; the step is logged as redundant and nothing is sent to the simulator
Goals are written by hand from the task sentence (MAT-THOR ground-truth files are not in the repo).
"""

IMG = "Collaborate-Dont-Assign/experiment/image/downscale/matthor"

PLANS = {
    "mat_compound": {
        "scene": "FloorPlan414",
        "task": "Turn on Sink faucet and put toilet paper in the trash",
        "positions": f"{IMG}/mat_compound/task1/mat_compound_FP414_positions.json",
        "steps": [
            {"t": 0, "robot": "R3", "src": "[LOCAL] Pick up the toilet paper on the floor.",
             "acts": [("Pickup", "ToiletPaper", {"where": "Floor"})]},
            {"t": 0, "robot": "R4", "src": "[LOCAL] Turn on the sink faucet in the sink.",
             "acts": [("ToggleOn", "Faucet", {"near": "Sink"})]},
            {"t": 1, "robot": "R3", "src": "[LOCAL] Put down the toilet paper on the trash.",
             "acts": [("Put", "GarbageCan", {})]},
            {"t": 2, "robot": "R3", "src": "[LOCAL] Turn on the faucet in the sink.",
             "acts": [("ToggleOn", "Faucet", {"near": "Sink"})]},
        ],
        "goals": [
            {"name": "sink faucet on", "toggled": ["Faucet", True], "near": "Sink"},
            {"name": "toilet paper in trash", "in": ["ToiletPaper", "GarbageCan"]},
        ],
    },
    "mat_compound_2": {
        "scene": "FloorPlan201",
        "task": "Put the watch and Keychain inside the drawer, and turn on TV",
        "positions": f"{IMG}/mat_compound/task2/mat_compound_2_FP201_positions.json",
        "steps": [
            {"t": 0, "robot": "R2", "src": "[LOCAL] Pick up the watch and the keychain on the table. "
                                           "/ [t=1] Put down the watch and the keychain in the drawer. (trip 1: watch)",
             "acts": [("Pickup", "Watch", {}), ("Put", "Drawer", {})]},
            {"t": 1, "robot": "R2", "src": "(same two batched steps, trip 2: keychain)",
             "acts": [("Pickup", "KeyChain", {}), ("Put", "Drawer", {})]},
            {"t": 2, "robot": "R2", "src": "[LOCAL] Turn on the TV on the tv stand.",
             "acts": [("ToggleOn", "Television", {})]},
            {"t": 3, "robot": "R2", "src": "[HELP] Turn on the TV for R1 in the living room.",
             "acts": [("ToggleOn", "Television", {})]},
        ],
        "goals": [
            {"name": "watch in drawer", "in": ["Watch", "Drawer"]},
            {"name": "keychain in drawer", "in": ["KeyChain", "Drawer"]},
            {"name": "TV on", "toggled": ["Television", True]},
        ],
    },
    "mat_compound_3": {
        "scene": "FloorPlan303",
        "task": "Put the baseballbat and tennis racket on the bed and turn off the light",
        "positions": f"{IMG}/mat_compound/task3/mat_compound_3_FP303_positions.json",
        "steps": [
            {"t": 0, "robot": "R1", "src": "[LOCAL] Turn off the lamp on the desk.",
             "acts": [("ToggleOff", "DeskLamp", {})]},
            {"t": 0, "robot": "R3", "src": "[LOCAL] Pick up the baseball bat on the corner.",
             "acts": [("Pickup", "BaseballBat", {})]},
            {"t": 0, "robot": "R4", "src": "[LOCAL] Pick up the tennis racket on the floor.",
             "acts": [("Pickup", "TennisRacket", {"where": "Floor"})]},
            {"t": 1, "robot": "R3", "src": "[LOCAL] Put down the baseball bat on the bed.",
             "acts": [("Put", "Bed", {})]},
            {"t": 1, "robot": "R4", "src": "[LOCAL] Put down the tennis racket on the bed.",
             "acts": [("Put", "Bed", {})]},
            {"t": 2, "robot": "R3", "src": "[LOCAL] Turn off the light in the bedroom.",
             "acts": [("ToggleOff", "LightSwitch", {})]},
            {"t": 2, "robot": "R4", "src": "[HELP] Bring the tennis racket for R3 to the bedroom.",
             "acts": [("Pickup", "TennisRacket", {"skip": "racket is already on the bed in this room"})]},
        ],
        "goals": [
            {"name": "baseball bat on bed", "in": ["BaseballBat", "Bed"]},
            {"name": "tennis racket on bed", "in": ["TennisRacket", "Bed"]},
            {"name": "light off", "toggled": ["LightSwitch", False]},
        ],
    },
    "mat_compound_7": {
        "scene": "FloorPlan15",
        "task": "Put apple in fridge and switch off the light",
        "positions": f"{IMG}/mat_compound/task7/mat_compound_7_FP15_positions.json",
        "steps": [
            {"t": 0, "robot": "R1", "src": "[LOCAL] Pick up the apple on the counter.",
             "acts": [("Pickup", "Apple", {"where": "CounterTop"})]},
            {"t": 0, "robot": "R2", "src": "[HELP] Pick up the apple for R1 in the kitchen.",
             "acts": [("Pickup", "Apple", {})]},
            {"t": 1, "robot": "R1", "src": "[LOCAL] Put down the apple in the fridge.",
             "acts": [("Put", "Fridge", {})]},
            {"t": 2, "robot": "R1", "src": "[LOCAL] Switch off the light in the kitchen.",
             "acts": [("ToggleOff", "LightSwitch", {})]},
        ],
        "goals": [
            {"name": "apple in fridge", "in": ["Apple", "Fridge"]},
            {"name": "light off", "toggled": ["LightSwitch", False]},
        ],
    },
    "mat_complex_3": {
        "scene": "FloorPlan15",
        "task": "put mug in the coffee machine and switch on the coffee machine",
        "positions": f"{IMG}/mat_complex/task3/mat_complex_3_FP15_positions.json",
        "steps": [
            {"t": 0, "robot": "R2", "src": "[LOCAL] Pick up the mug on the counter.",
             "acts": [("Pickup", "Mug", {"where": "CounterTop"})]},
            {"t": 1, "robot": "R2", "src": "[LOCAL] Put the mug on the coffee machine.",
             "acts": [("Put", "CoffeeMachine", {})]},
            {"t": 2, "robot": "R2", "src": "[LOCAL] Turn on the coffee machine on the coffee machine.",
             "acts": [("ToggleOn", "CoffeeMachine", {})]},
        ],
        "goals": [
            {"name": "mug in coffee machine", "in": ["Mug", "CoffeeMachine"]},
            {"name": "coffee machine on", "toggled": ["CoffeeMachine", True]},
        ],
    },
    "mat_complex_9": {
        "scene": "FloorPlan303",
        "task": "Put the book in the box, turn on the mobile phone, and clear the desk",
        "positions": f"{IMG}/mat_complex/task9/mat_complex_9_FP303_positions.json",
        "steps": [
            {"t": 0, "robot": "R1", "src": "[LOCAL] Pick up the mug on the desk.",
             "acts": [("Pickup", "Mug", {"where": "Desk"})]},
            {"t": 0, "robot": "R3", "src": "[LOCAL] Pick up the book on the desk.",
             "acts": [("Pickup", "Book", {"where": "Desk"})]},
            {"t": 1, "robot": "R1", "src": "[LOCAL] Put down the mug on the floor.",
             "acts": [("Put", "Floor", {})]},
            {"t": 1, "robot": "R3", "src": "[LOCAL] Put down the book in the box.",
             "acts": [("Put", "Box", {})]},
            {"t": 2, "robot": "R1", "src": "[LOCAL] Pick up the pen on the desk.",
             "acts": [("Pickup", "Pen", {"where": "Desk"})]},
            {"t": 2, "robot": "R3", "src": "[LOCAL] Turn on the mobile phone on the desk.",
             "acts": [("ToggleOn", "CellPhone", {"where": "Desk"})]},
            {"t": 3, "robot": "R1", "src": "[LOCAL] Put down the pen on the floor.",
             "acts": [("Put", "Floor", {})]},
            {"t": 3, "robot": "R3", "src": "[LOCAL] Pick up the laptop and the mobile phone on the desk. "
                                           "/ [t=4] Put down the laptop and the mobile phone on the floor. (trip 1: laptop)",
             "acts": [("Pickup", "Laptop", {"where": "Desk"}), ("Put", "Floor", {})]},
            {"t": 4, "robot": "R1", "src": "[LOCAL] Pick up the scissors on the desk.",
             "acts": [("Pickup", None, {"named": "scissors"})]},
            {"t": 4, "robot": "R3", "src": "(same two batched steps, trip 2: mobile phone)",
             "acts": [("Pickup", "CellPhone", {"where": "Desk"}), ("Put", "Floor", {})]},
            {"t": 5, "robot": "R1", "src": "[LOCAL] Put down the scissors on the floor.",
             "acts": [("Put", "Floor", {})]},
        ],
        "goals": [
            {"name": "book in box", "in": ["Book", "Box"]},
            {"name": "mobile phone on", "toggled": ["CellPhone", True]},
            {"name": "desk clear", "empty": "Desk"},
        ],
    },
}
