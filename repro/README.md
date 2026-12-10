# Grasp reproduction: cloud MuJoCo vs local MuJoCo

In Cyberwave's cloud simulation the SO-101 never lifted the 3 cm, 20 g cube. The same scene, exported
with `cw_export_mujoco_scene` and run locally with the same poses and command stream, lifts it every time.
This folder holds the local half of the comparison, measured rather than commanded.

```bash
python repro/local_grasp_probe.py      # needs the meshes: ./tenmin_twin/scene/fetch_assets.sh
```

## What it does

`local_grasp_probe.py` runs `tenmin.py`'s own `Physics` and `Packer` classes (same scene, poses, 20 Hz cosine-eased
stream and timestep) through one CHIPS grasp. Every 10 ms it reads the gripper joint's **measured** angle
from MuJoCo, plus the cube's height, the number of jaw-to-cube contacts and the gripper actuator torque.

- `joint_log_local_-10.txt`, `_+5.txt`, `_+1.txt`: one log per close command, columns
  `t_s cmd_deg meas_deg cube_lift_mm jaw_contacts grip_torque_Nm`.
- `local_summary.json`: the summary of both parts below.

## Results

**Part 1: the three close commands tried in the cloud.** Locally, the jaw stops on the cube at the same angle
whatever it is told, because the cube's width sets that angle. It keeps its grip through the lift.

| Close command | Measured at first contact | Measured at end of lift | Cube lifted |
|---|---|---|---|
| −10° | 8.77° | 8.82° | 77.4 mm |
| 5° | 8.80° | 8.87° | 77.6 mm |
| 1° | 8.60° | 8.83° | 77.5 mm |

**Part 2: one change at a time to the exported model, at the 5° command.** The cloud signature is a measured jaw
angle that closes to the command, as if nothing were between the fingers.

| Change | Measured at end of lift | Cube lifted |
|---|---|---|
| None (export as-is) | 8.87° | 77.6 mm |
| Gripper torque limit 3.5 → 35 N·m | 8.87° | 77.6 mm |
| Finger pads use the scene's generic soft contact | 5.29° | 77.6 mm |
| Finger pads don't collide | 5.11° | not lifted |

The torque limit changes nothing at this setting: the 5° command asks for about 3.3 N·m against a 3.5 N·m limit.
Only the finger-pad contact settings move the measured angle to the command.

Results come from MuJoCo 4.1.0. The cloud observations, and the measured cloud angles quoted in the main
README, came from runs on Cyberwave's simulator during the buildathon week.
