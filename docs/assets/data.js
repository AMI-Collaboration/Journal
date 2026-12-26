// Everything shown in the case studies, tables and videos. Values are copied from the result files.
// Sources: experiment/results/final/run1/4robot/**/ours_cda.json, judge*.json,
//          ai2thor_sim/screenshot/replay/**/log.json, ai2thor_sim/replay/plans.py

const CASES = [
  {
    id: "abstract",
    kind: "Abstract task",
    kindNote: "everyday-language instruction, four rooms, deadline",
    task: "I overslept and have to leave for work in 10 minutes. Pack something quick to eat and put it in the living room so I can grab it on the way out, and also gather the things I need for work and put them in the living room.",
    meta: "4 robots · 4 rooms · 10-minute deadline · makespan 5 steps",
    topview: { src: "assets/img/abstract/topview.jpg", w: 960, h: 720,
      caption: "Initial layout (top view). One robot per room; no robot can see another room. The user is in the living room." },
    robots: [
      { id: "R1", type: "Gripper", room: "kitchen", where: "FloorPlan14", note: "fixed" },
      { id: "R2", type: "Mobile_Light", room: "living room", where: "FloorPlan214", note: "mobile" },
      { id: "R3", type: "Mobile_Heavy", room: "bathroom", where: "FloorPlan402", note: "mobile" },
      { id: "R4", type: "Mobile_Light", room: "bedroom", where: "FloorPlan302", note: "mobile" },
    ],
    steps: 5,
    plan: {
      R1: [["LOCAL", "Pick up the bread and the lettuce on the counter."], ["LOCAL", "Put down the bread and the lettuce on the counter."], ["ASK_HELP", "Ask R2 to bring the bread to the living room."], null, null],
      R2: [["LOCAL", "Move to the kitchen."], ["LOCAL", "Pick up the bread on the counter in the kitchen."], ["HELP", "Bring the bread for R1 to the living room."], ["LOCAL", "Put down the bread."], null],
      R3: [null, null, null, null, null],
      R4: [["LOCAL", "Pick up the laptop on the desk."], null, null, ["LOCAL", "Bring the laptop to the living room."], ["LOCAL", "Put down the laptop in the living room."]],
    },
    story: "<strong>How the plan formed:</strong> R1 offered the bread on its counter and R4 offered to move the laptop from the bedroom. R2 and R3 saw neither food nor work items in their rooms and offered to help. R1 is fixed and cannot carry the bread out of the kitchen, so it issued an <code>ASK_HELP</code> without naming a helper. R2, R3 and R4 all volunteered. The alignment stage selected R2 because it gives the shortest makespan within the deadline; R3 was left without steps, and R4 moves the laptop in parallel.",
    scores: {
      title: "LLM-judge scores for this task (0–5)",
      cols: ["TF", "GF", "SC", "CQ"],
      rows: [["CDA (ours)", 5, 5, 5, 5], ["Central", 4, 2, 2, 2], ["Independent", 3, 3, 2, 2], ["SMART-LLM", 3, 5, 5, 2], ["LaMMA-P", 2, 2, 1, 1]],
      note: "On the same task, the Central baseline had R1 in the kitchen hand items directly to a robot in the living room, and SMART-LLM assigned no robot to carry the bread for R1, so the food never reached the living room. In AI2-THOR, all 11 actions of the CDA plan succeeded and all 3 goal conditions were met.",
    },
  },
  {
    id: "simple",
    kind: "Simple task",
    kindNote: "list of goals, four rooms",
    task: "Wash lettuce, clear ottoman, store CD, fill the bathtub",
    meta: "4 robots · 4 rooms · 10-minute deadline · makespan 3 steps",
    topview: null,
    robots: [
      { id: "R1", type: "Mobile_Light", room: "kitchen", where: "FloorPlan3", note: "mobile" },
      { id: "R2", type: "Mobile_Light", room: "living room", where: "FloorPlan203", note: "mobile" },
      { id: "R3", type: "Mobile_Heavy", room: "bedroom", where: "FloorPlan303", note: "mobile" },
      { id: "R4", type: "Mobile_Light", room: "bathroom", where: "FloorPlan403", note: "mobile" },
    ],
    steps: 3,
    plan: {
      R1: [["LOCAL", "Pick up the lettuce in the sink."], ["LOCAL", "Wash the lettuce in the sink."], ["LOCAL", "Put down the lettuce in the sink."]],
      R2: [["LOCAL", "Pick up the remote control on the ottoman."], ["LOCAL", "Put down the remote control on the coffee table."], ["HELP", "Store the CD for R3 in the living room."]],
      R3: [["LOCAL", "Pick up the CD on the shelf."], ["LOCAL", "Bring the CD to the living room."], ["ASK_HELP", "Ask R2 to store the CD."]],
      R4: [["LOCAL", "Fill the bathtub in the bathtub."], null, null],
    },
    story: "<strong>How the plan formed:</strong> Each robot took the goal it could do in its own room: the lettuce for R1, the ottoman for R2, the CD for R3 and the bathtub for R4. R3 brought the CD to the living room and asked for a robot to store it. R2 and R4 volunteered. The alignment stage selected R2, which was already in the living room and needed no extra movement, so the whole plan finishes in three steps.",
    scores: {
      title: "LLM-judge scores for this task (0–5)",
      cols: ["TF", "GF", "SC", "CQ"],
      rows: [["CDA (ours)", 5, 5, 5, 5], ["Central", 3, 2, 4, 3], ["Independent", 3, 2, 1, 1], ["SMART-LLM", 1, 1, 1, 1], ["LaMMA-P", 3, 3, 4, 3]],
      note: "With the Independent baseline several robots washed the same lettuce, and the Central baseline stored the CD on a living-room shelf that does not exist. No top view or simulation replay is available for this task.",
    },
  },
  {
    id: "matthor",
    kind: "MAT-THOR task",
    kindNote: "benchmark task, single room",
    task: "Put the baseballbat and tennis racket on the bed and turn off the light",
    meta: "4 robots · 1 room (FloorPlan303) · no deadline · makespan 3 steps",
    topview: { src: "assets/img/matthor/topview.jpg", w: 640, h: 480,
      caption: "Initial layout (top view). The four robots share one bedroom but stand at different places and face different ways, so they see different objects." },
    robots: [
      { id: "R1", type: "Gripper", room: "bedroom", where: "by the desk", note: "fixed" },
      { id: "R2", type: "Gripper", room: "bedroom", where: "top of the room", note: "fixed" },
      { id: "R3", type: "Mobile_Heavy", room: "bedroom", where: "centre", note: "mobile" },
      { id: "R4", type: "Mobile_Light", room: "bedroom", where: "right side", note: "mobile" },
    ],
    steps: 3,
    plan: {
      R1: [["LOCAL", "Turn off the lamp on the desk."], null, null],
      R2: [null, null, null],
      R3: [["LOCAL", "Pick up the baseball bat on the corner."], ["LOCAL", "Put down the baseball bat on the bed."], ["LOCAL", "Turn off the light in the bedroom."]],
      R4: [["LOCAL", "Pick up the tennis racket on the floor."], ["LOCAL", "Put down the tennis racket on the bed."], ["HELP", "Bring the tennis racket for R3 to the bedroom.", "skipped at execution: the racket is already on the bed"]],
    },
    story: "<strong>How the plan formed:</strong> R1 is fixed by the desk and turns off the lamp within its reach. The two mobile robots split the carrying: R3 takes the baseball bat and R4 the tennis racket, in parallel. R2 is fixed with nothing to do within reach and has no steps; work is not spread over robots just because they are available. The final <code>HELP</code> step repeats work that is already done. It is a duplicate left in the plan, and the executor skipped it.",
    scores: {
      title: "Execution in AI2-THOR",
      cols: ["Exe", "GCR", "SR"],
      rows: [["CDA (ours)", "1.00", "1.00", "1.00"]],
      sim: true,
      note: "MAT-THOR tasks are evaluated by execution in the simulator. All 6 actions succeeded and all 3 goal conditions (bat, racket, light) were met.",
    },
  },
];

// Ten abstract tasks, mean over the judge files of run 1 and run 3 (mean of TF, GF, SC, CQ; 0–5)
const AGG = {
  cols: ["2 robots", "4 robots", "6 robots"],
  rows: [
    ["Central", 2.69, 2.70, 2.43],
    ["Independent", 2.43, 2.26, 1.77],
    ["SMART-LLM", 2.03, 2.06, 1.97],
    ["LaMMA-P", 1.69, 1.90, 1.45],
    ["CDA (ours)", 3.31, 3.52, 2.80],
  ],
};

// AI2-THOR replays (screenshot/replay/**/log.json)
const SIM = [
  ["mat_compound", "Turn on Sink faucet and put toilet paper in the trash", 0.75, 1.0, 1],
  ["mat_compound_2", "Put the watch and Keychain inside the drawer, and turn on TV", 0.833, 1.0, 1],
  ["mat_compound_3", "Put the baseballbat and tennis racket on the bed and turn off the light", 1.0, 1.0, 1],
  ["mat_compound_7", "Put apple in fridge and switch off the light", 0.75, 1.0, 1],
  ["mat_complex_3", "put mug in the coffee machine and switch on the coffee machine", 1.0, 1.0, 1],
  ["mat_complex_9", "Put the book in the box, turn on the mobile phone, and clear the desk", 0.846, 0.667, 0],
];

const VIDEOS = [
  { src: "assets/video/abstract_task1_n4.mp4", poster: "assets/video/abstract_task1_n4_poster.jpg",
    caption: "Abstract task (4 robots, 4 rooms): pack something to eat and gather my work things in the living room; I leave in 10 minutes." },
  { src: "assets/video/abstract_task3_n2.mp4", poster: "assets/video/abstract_task3_n2_poster.jpg",
    caption: "Abstract task (2 robots, 2 rooms): video call in 5 minutes; the room is dark and the desk needs to look presentable." },
  { src: "assets/video/matthor_compound_3.mp4", poster: "assets/video/matthor_compound_3_poster.jpg",
    caption: "MAT-THOR compound task (4 robots): put the baseball bat and tennis racket on the bed and turn off the light." },
  { src: "assets/video/matthor_complex_3.mp4", poster: "assets/video/matthor_complex_3_poster.jpg",
    caption: "MAT-THOR complex task (4 robots): put the mug in the coffee machine and switch on the coffee machine." },
];
