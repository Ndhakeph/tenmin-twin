# TenMin Twin

**An order comes in, the arm packs it, and every pick is verified: a dark-store packing cell as a Cyberwave digital twin.**

![Python 3.12](https://img.shields.io/badge/python-3.12-3776AB)
![MuJoCo](https://img.shields.io/badge/physics-MuJoCo-4B8BBE)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

![Demo: the arm picks a decoy, the camera catches it, the line holds, the item is rejected and re-picked](docs/demo.gif)

*A sabotaged order: the arm grabs the red decoy instead of SOAP. The overhead camera flags it, the line stops for a human, and with no approval the item goes to the reject bin and the right one is re-picked. [Full 72 s video](docs/tenmin_demo.mp4), recorded at the buildathon; its end card shows that day's tally.*

I built this at the Cyberwave Buildathon in Pune (5 Dec 2026). A 10-minute grocery dark store has one job at the packing station: get the right item into the bag. I wanted to see what it takes for a robot arm to do that job in a way you could trust. The arm should not only act; it should check its own work, stop when the check disagrees, and leave a record a person can audit afterwards.

The part I care about most is the reliability work. That covers how the verifier is graded, and a grasp failure I traced between Cyberwave's cloud simulator and a local MuJoCo run of the same exported scene.

## How it works

Each item goes through the same loop: **pick → stage on a QC pad → park the arm out of view → camera verdict → pack or HOLD**.

```mermaid
flowchart LR
    A["Order JSON<br/>(CLI, or HTTP POST to a<br/>Cyberwave workflow)"] --> B{"validate_order<br/>(reject before any motion)"}
    B -->|bad| X["REJECTED<br/>no motion"]
    B --> C["Pick item from its slot<br/>(SO-101, MuJoCo contacts)"]
    C --> D["Stage on QC scan pad<br/>park arm out of camera view"]
    D --> E["Overhead camera frame<br/>colour classifier on pad ROI"]
    E -->|match| F["Pack into tote"]
    E -->|mismatch| G["HOLD: Cyberwave alert<br/>+ human y/N (default N)"]
    G -->|N| H["Reject bin, re-pick"]
    G -->|y| F
    H --> C
    F --> I["Audit log<br/>JSON + evidence frame per pick<br/>+ physics ground truth per place"]
    H --> I
```

- **Order intake.** `tenmin.py --order '{...}'` directly, or `order.sh` sends an HTTP POST to the Cyberwave workflow *TenMin: order to tote*. The workflow raises an alert on the arm's twin, and `order_listener.py` claims the alert and runs the order. Any order system that can send an HTTP request can drive the cell.
- **Fail fast.** `validate_order` refuses malformed JSON, unknown SKUs, empty orders, duplicate SKUs (each slot stocks one unit), and any `order_id` that isn't a safe filename (the ID names the audit file) before the arm moves.
- **Act.** The arm runs in MuJoCo on the scene exported from Cyberwave. Poses come from IK and are stored in `poses.json`. The gripper is commanded to 5°, a few degrees past where the jaw meets a 3 cm cube (8.6–8.8°, measured): a squeeze, not a crush.
- **Verify.** The arm places the item on a QC pad, then parks out of the camera's view so it can't block the frame. An HSV colour classifier reads the pad region of the overhead frame and returns `{item_in_tote, match, confidence}`.
- **Govern.** On a mismatch the line stops, a Cyberwave alert fires, and the terminal asks a human. Pressing Enter, closed stdin or no one at the keyboard all count as **no**: the item goes to the reject bin and the cell re-picks, up to 2 attempts before it escalates. If a pick comes up empty, the camera sees a bare pad and the cell retries, then escalates instead of reporting success.
- **Audit.** Every step is a timestamped line. Every pick saves an annotated evidence frame. Every placement records where MuJoCo actually put the cube (`physics_truth`), a reference the camera never sees.

## Results

Two references, and the cell controls neither of them. Camera verdicts are scored against what the arm was actually sent to pick (known by construction: a decoy is the only wrong item). Every placement is scored against where MuJoCo actually put the cube.

| Run set | Orders packed + verified | Decoys caught by camera | False alarms on correct picks | Placements confirmed by physics |
|---|---|---|---|---|
| Buildathon runs, 5 Dec ([`tenmin_twin/audit/PUN-*`](tenmin_twin/audit)) | 12 / 12 | 5 / 5 | 0 / 22 | 27 / 27 |
| `eval_suite.py`, fresh run (every SKU pair, clean + decoy, plus singles) | 15 / 15 | 6 / 6 | 0 / 27 | 33 / 33 |

Evidence frames from one sabotaged order ([`PUN-2002`](tenmin_twin/audit/PUN-2002.json)):

| HOLD: decoy on the pad | PASS: re-picked SOAP |
|---|---|
| ![HOLD frame](tenmin_twin/audit/PUN-2002/00_WRONG_hold.jpg) | ![PASS frame](tenmin_twin/audit/PUN-2002/00_SOAP_pass.jpg) |

The verifier passes this suite because the SKUs are separable by colour by design. The suite exists so that a harder verifier (see [What's next](#whats-next)) can be dropped in and scored the same way.

## Reliability investigation: the grasp that held locally but not in the cloud

**The symptom.** In Cyberwave's cloud MuJoCo (`cw.affect("simulation")`), the SO-101 never lifted the 3 cm, 20 g cube:

- commanded fully closed (−10°), the jaw flung the cube about 18 cm;
- closed to 5° (3° past contact), it nudged the cube;
- closed to 1°, it touched the cube but never lifted it.

The same scene, exported with `cw_export_mujoco_scene` and run in local MuJoCo with the same poses and the same 20 Hz eased `set_joints` stream, lifted and placed it every time. Overhead frames from both runs showed the arm in the same pose. So the geometry and the motion matched, and the difference had to be in how the grip itself was simulated.

**The first obstacle: the state API reported my own command.** In simulation, `twin.get_joints()` returned in 0.00 s with the last angle I had sent. The Cyberwave team later confirmed the SDK caches commanded values. They pointed me to `twin.subscribe_joints(callback)` filtered to `source_type="sim"`, which streams the joint positions MuJoCo actually computes. Measured that way, the cloud jaw met the cube at 8.76° and then closed to the commanded 5.00° within about 1.1 s of the lift starting: nothing was between the fingers any more.

**Measuring the local side.** [`repro/local_grasp_probe.py`](repro) replays the cell's own grasp code on the exported scene and logs the measured jaw angle, the jaw-to-cube contacts and the cube height every 10 ms. Locally, the jaw stops on the cube at 8.6–8.8° whatever the command, because the cube's width sets that angle. It holds about 8.8° through the lift, and the cube rises 77.5 mm.

| Close command | Cloud (buildathon) | Local: measured at contact | Local: measured at end of lift | Local: cube lifted |
|---|---|---|---|---|
| −10° | cube flung ~18 cm | 8.77° | 8.82° | 77.4 mm |
| 5° | cube nudged | 8.80° | 8.87° | 77.6 mm |
| 1° | touched, not lifted | 8.60° | 8.83° | 77.5 mm |

**Narrowing it down.** I changed one thing at a time in the exported model, at the cell's 5° setting, and looked for the cloud signature: a measured jaw angle that closes all the way to its command.

| Candidate cause | How it was tested | Result |
|---|---|---|
| Cloud writes joint positions directly (`qpos`), bypassing the actuators | Asked the Cyberwave team | Ruled out: the cloud controller writes to `data.ctrl` |
| Command rate limit (position actuators are capped at 1.5 rad/s in the cloud) | Computed the peak rate of the cell's eased gripper stream | Ruled out at this setting: the stream peaks at 1.12 rad/s |
| Gripper torque limit | Raised it locally from 3.5 to 35 N·m | No effect: the jaw still stops at 8.87° and the cube lifts |
| Finger-pad contact settings | Gave the stiff finger pads the scene's generic soft contact | The jaw closes to 5.29°, the cloud signature |
| Finger-pad collision | Turned the finger pads' collision off | The jaw closes to 5.11° and the cube is never lifted |

Only the finger-pad contact changes reproduce the measured cloud behaviour. That points the remaining difference at how the deployed cloud model resolves finger-to-cube contact, rather than at the controller or the command stream. I shared the environment and the reproduction details with the Cyberwave team so they can compare their deployed gripper and contact settings against the export.

**What the cell does meanwhile.** Physics runs locally on the exported scene, and every joint command is mirrored to the cloud twin, so the browser view stays live while grasps behave correctly.

## What's real and what's simulated

| Part | Status |
|---|---|
| Scene (arm, SKUs, QC pad, tote, reject bin, camera, shelving) | Real Cyberwave environment, built through the Cyberwave MCP server, exported to [`tenmin_twin/scene/`](tenmin_twin/scene) |
| Grasping and contact physics | Real MuJoCo physics, run locally on the exported scene |
| Camera and vision check | Frames rendered from the scene's overhead camera; deterministic HSV colour classifier |
| Browser view | The Cyberwave twin mirrors every joint command (kinematic playground: the arm moves, the cubes don't) |
| HOLD alert | Real Cyberwave alert on the arm's twin |
| Order intake | Real Cyberwave workflow run: HTTP POST → workflow → alert → cell |
| Robot hardware | None. Everything is simulation. |

## Run it

Offline needs no account and no credentials. Python 3.10 or newer; I test on 3.12.

```bash
git clone https://github.com/Ndhakeph/tenmin-twin && cd tenmin-twin
python3.12 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
./tenmin_twin/scene/fetch_assets.sh                     # SO-101 meshes from upstream, checksum-verified
python tenmin_twin/tenmin.py --no-mirror --order '{"order_id":"DEMO-1","items":["MILK","CHIPS"]}'
python tenmin_twin/tenmin.py --no-mirror --inject-error --order '{"order_id":"DEMO-2","items":["SOAP"]}'
python tenmin_twin/eval_suite.py                        # 15 orders, about a minute, exits non-zero on any miss
python repro/local_grasp_probe.py                       # measured jaw angles + one-change-at-a-time grasp test
mjpython tenmin_twin/tenmin.py --viewer --no-mirror --order '{"order_id":"DEMO-3","items":["SOAP"]}'  # watch it (macOS)
```

Audit records land in `tenmin_twin/audit/<order_id>.json`, with evidence frames in `tenmin_twin/audit/<order_id>/`.

**Connected to Cyberwave.** Without `--no-mirror`, the cell mirrors motion to a Cyberwave twin and raises HOLD alerts there. The environment, twin and workflow IDs at the top of `tenmin.py`, `order_listener.py` and `order.sh` point at my workspace. To run connected in yours, recreate the scene, swap in your IDs and put `CYBERWAVE_API_KEY` in `tenmin_twin/.env` (see [`.env.example`](tenmin_twin/.env.example)).

## Repository layout

```
tenmin_twin/
  tenmin.py           the packing cell: validate → pick → stage → verify → pack or HOLD → audit
  eval_suite.py       reproducible order matrix: verdicts vs intended picks, placements vs physics
  order_listener.py   runs orders raised by the Cyberwave workflow
  order.sh            sends an order to the workflow over HTTP
  poses.json          IK joint poses (degrees) and the gripper squeeze setting
  scene/              Cyberwave-exported MuJoCo scene + mesh fetch script
  audit/PUN-*         audit records and evidence frames from the buildathon runs
repro/                cloud vs local grasp reproduction
docs/                 demo GIF and buildathon video
```

## What I learned

- **Commanded joint values aren't measurements.** A state API that echoes the last command will always look healthy. In the cloud sim, `get_joints()` handed back the gripper angle I had just sent, so it said nothing about the jaw against the cube. Debugging the grasp needed a signal the controller didn't produce.
- **Grade against references the system can't influence.** A cell that reports its own success proves little. I score each camera verdict against the pick the arm was actually sent to make, and each placement against where the simulator actually put the cube. The same rule carries to any agent eval: score against an independent oracle, never against the agent's own report.
- **Design the cell for the sensor.** My first plan was to check items inside the tote. I moved the check onto a dedicated QC pad, taken only after the arm parks out of view, so the camera sees one item on a known background. That controlled frame is why a simple deterministic check is enough here, and why any failure it reports is easy to interpret.

## What's next

1. **A verifier that can fail.** Swap the colour classifier for a detector or VLM on real SKU packshots, and grow `eval_suite.py` with adversarial cases: look-alike packaging, partial occlusion, lighting changes. The harness already scores any verifier against the same independent references.
2. **Approvals off the terminal.** Move the y/N gate into a Cyberwave workflow approval step, so a HOLD reaches a supervisor's phone or dashboard and the decision lands in the same audit trail.
3. **Sim to real.** Run the same cell on a physical SO-101 with the same audit format and the same measured-joint logging, so a hardware grasp can be compared against both simulators line by line, starting with the jaw angle at contact.

## How I built it

I built the scene through the Cyberwave MCP server with Claude Code as the agent, and wrote the control loop on the Cyberwave Python SDK (0.7.6). Grasping and camera frames come from MuJoCo. Robot meshes: [SO-ARM100](https://github.com/TheRobotStudio/SO-ARM100) by TheRobotStudio (Apache-2.0), fetched at setup time.

MIT licensed. See [LICENSE](LICENSE).
