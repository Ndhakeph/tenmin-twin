#!/usr/bin/env python3
"""Measure the SO-101 grasp in local MuJoCo on the Cyberwave-exported scene.

Replays the packing cell's own grasp sequence for one SKU (aim -> descend -> close -> lift) and logs what
the simulator MEASURES, not what was commanded, every 10 ms:
    t_s  cmd_deg  meas_deg  cube_lift_mm  jaw_contacts  grip_torque_Nm

Part 1 runs the three close commands that were tried in Cyberwave's cloud simulation: -10 deg (fully
closed), 5 deg (3 deg past contact, the cell's setting) and 1 deg. It writes repro/joint_log_local_<cmd>.txt.
Part 2 changes one thing at a time in the exported model, at the cell's 5 deg setting, to see which change
reproduces the cloud signature: a measured jaw angle that closes all the way to the command.

    python repro/local_grasp_probe.py            # a few seconds; writes the logs + repro/local_summary.json
"""
import json, math, sys
from pathlib import Path
import mujoco
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tenmin_twin"))
import tenmin  # noqa: E402  (the cell itself: same scene, poses, easing and timing)

SKU, COMMANDS, LOG_EVERY = "CHIPS", (-10.0, 5.0, 1.0), 0.01
A = tenmin.ARM_ID.replace("-", "")
PADS = ("fixed_finger_pad", "moving_finger_pad", "jaw_root")

def _pads(m, fn):
    for n in PADS:
        fn(m, mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_GEOM, f"{A}__{n}"))

def _soft(m, g):        # the scene's generic collision contact instead of the pads' stiff override
    m.geom_solref[g] = [0.02, 1]; m.geom_solimp[g][:3] = [0.7, 0.9, 0.02]; m.geom_priority[g] = 1

def _no_collide(m, g):
    m.geom_contype[g] = 0; m.geom_conaffinity[g] = 0

VARIANTS = {
    "export as-is": lambda m, a: None,
    "grip torque limit 3.5 -> 35 Nm": lambda m, a: m.actuator_forcerange.__setitem__(a, [-35.0, 35.0]),
    "finger pads: generic soft contact": lambda m, a: _pads(m, _soft),
    "finger pads: no collision": lambda m, a: _pads(m, _no_collide),
}

class ProbedPhysics(tenmin.Physics):
    """tenmin.Physics, stepping identically, with a measurement taken every LOG_EVERY seconds."""
    def __init__(self):
        super().__init__(viewer=False, realtime=False)
        m = self.m
        self.cube = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, f"procedural__sku_{SKU.lower()}__0")
        self.jaws = {mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, f"{A}__{b}") for b in ("jaw", "gripper")}
        self.qadr = m.jnt_qposadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, f"{A}___6")]
        self.z0, self.t, self.rows = None, 0.0, []

    def hold(self, q, secs):
        self.d.ctrl[self.act] = np.radians([q[f"_{i}"] for i in range(1, 7)])
        every = max(1, round(LOG_EVERY / self.m.opt.timestep))
        for k in range(int(secs / self.m.opt.timestep)):
            mujoco.mj_step(self.m, self.d)
            self.t += self.m.opt.timestep
            if k % every == 0:
                self.rows.append(self.sample(q["_6"]))

    def sample(self, cmd):
        d, gb = self.d, self.m.geom_bodyid
        if self.z0 is None:
            self.z0 = d.xpos[self.cube][2]
        touching = sum(1 for c in d.contact[:d.ncon]
                       if {gb[c.geom1], gb[c.geom2]} & self.jaws and self.cube in (gb[c.geom1], gb[c.geom2]))
        return (round(self.t, 3), cmd, round(math.degrees(d.qpos[self.qadr]), 2),
                round((d.xpos[self.cube][2] - self.z0) * 1000, 1), touching,
                round(float(d.actuator_force[self.act[5]]), 3))

class Quiet:
    def log(self, *a, **k): pass

def probe(close_deg, variant="export as-is", log=None):
    poses = json.loads((ROOT / "tenmin_twin" / "poses.json").read_text())
    poses["gripper"]["closed"] = close_deg
    phys = ProbedPhysics()
    VARIANTS[variant](phys.m, phys.act[5])
    pk = tenmin.Packer(phys, None, poses, Quiet())
    pk.move("home", grip="open", dwell=1.0)
    pk.grasp(SKU, SKU)                                    # ends lifted at above_<slot>
    rows = phys.rows
    if log:
        log.write_text("# t_s cmd_deg meas_deg cube_lift_mm jaw_contacts grip_torque_Nm\n"
                       + "\n".join(" ".join(map(str, r)) for r in rows) + "\n")
    first = next((r for r in rows if r[4] and r[1] == close_deg), None)
    return {"variant": variant, "close_cmd_deg": close_deg,
            "angle_at_first_contact_deg": first[2] if first else None,
            "angle_at_end_of_lift_deg": rows[-1][2], "cube_lift_mm": rows[-1][3],
            "log": str(log.relative_to(ROOT)) if log else None}

if __name__ == "__main__":
    out = {"commands": [probe(c, log=ROOT / "repro" / f"joint_log_local_{c:+.0f}.txt") for c in COMMANDS],
           "one_change_at_a_time": [probe(5.0, v) for v in VARIANTS]}
    for r in out["commands"] + out["one_change_at_a_time"]:
        print(f"{r['variant']:<34} close {r['close_cmd_deg']:+5.1f}  contact at {r['angle_at_first_contact_deg']}  "
              f"end of lift {r['angle_at_end_of_lift_deg']:6.2f} deg  cube lifted {r['cube_lift_mm']:5.1f} mm")
    (ROOT / "repro" / "local_summary.json").write_text(json.dumps(out, indent=2))
