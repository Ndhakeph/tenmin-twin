#!/usr/bin/env python3
"""TenMin Twin: an order comes in, the arm packs the tote, and every pick is checked.

    python tenmin.py --no-mirror --order '{"order_id":"DEMO-1","items":["MILK","CHIPS"]}'
    flags: --inject-error (pick the red decoy once)  --no-mirror (offline, no Cyberwave connection)

Physics + camera: MuJoCo on the scene exported from Cyberwave (scene/); every joint command is mirrored to
the Cyberwave twin (playground). Per item: slot -> QC pad -> camera verdict -> tote, or HOLD for a human.
"""
import argparse, io, json, math, os, re, sys, time
from datetime import datetime, timezone
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
ENV_ID = "cc800fa5-6692-4a4f-8bbe-3b8bb9096209"
ENV_URL = "https://cyberwave.com/nishads-workspace/envs/tenmin-twin-dark-store-packing-cell"
ARM_ID = "a23ed7d8-7000-4ba8-af0e-f4d9ea509720"      # SO-101 Packer
CAM_ID = "6371a00a-97ab-4515-a375-ab827e5bab3d"      # Overhead QC Camera
SKUS = {"MILK": "white", "CHIPS": "yellow", "SOAP": "blue"}   # catalogue: SKU -> cube colour
COLOUR_TO_SKU = {**{c: s for s, c in SKUS.items()}, "red": "WRONG ITEM", "empty": "NOTHING"}
DECOY = "WRONG"                                               # red cube, never a real SKU
ROI = (320, 192, 15)             # QC pad in the 640x360 overhead frame: centre x, centre y, half-size px
BINS = {"tote": (-0.283, 0.20), "reject": (-0.283, -0.20)}    # world XY of the two bins (ground truth)
MAX_ATTEMPTS = 2                 # per item, before the order is escalated
STOCK_PER_SKU = 1                # each slot in the cell holds one cube
C = {"g": "\033[32m", "r": "\033[41;97;1m", "y": "\033[33m", "c": "\033[36m", "d": "\033[2m", "x": "\033[0m"}

def load_dotenv():
    lines = (HERE / ".env").read_text().splitlines() if (HERE / ".env").exists() else []
    for k, v in (l.split("=", 1) for l in lines if "=" in l and not l.lstrip().startswith("#")):
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

class Audit:
    """Timestamped, human-readable log line per step + a JSON record per order."""
    def __init__(self, order_id, mode):
        self.order_id, self.mode, self.events, self.t0 = order_id, mode, [], time.time()
        self.dir = HERE / "audit" / order_id

    def log(self, step, item=None, status="ok", **detail):
        ts = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        self.events.append({"ts": ts, "step": step, "item": item, "status": status, **detail})
        colour = {"ok": C["g"], "PASS": C["g"], "HOLD": C["r"], "skip": C["y"], "info": C["c"], "retry": C["y"]}.get(status, "")
        extra = " ".join(f"{k}={v}" for k, v in detail.items())
        print(f"{C['d']}{ts[11:23]}{C['x']} {colour}{status:>6}{C['x']}  {self.order_id}  "
              f"{step:<12} {item or '':<6} {C['d']}{extra}{C['x']}", flush=True)

    def write(self, summary):
        out = HERE / "audit" / f"{self.order_id}.json"
        out.parent.mkdir(exist_ok=True)
        rec = {"order_id": self.order_id, "mode": self.mode, "environment": ENV_URL,
               "duration_s": round(time.time() - self.t0, 2), "summary": summary, "events": self.events}
        out.write_text(json.dumps(rec, indent=2))
        return out

def validate_order(raw):
    """Parse the order JSON and refuse bad input BEFORE any motion. Returns (order_id, items)."""
    order = json.loads(raw)
    if not isinstance(order, dict):
        raise ValueError("order must be a JSON object")
    oid = order.get("order_id")
    if not (isinstance(oid, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}", oid)):
        raise ValueError("order_id must be 1-32 chars of A-Z a-z 0-9 _ - (it names the audit file)")
    items = order.get("items")
    if not (isinstance(items, list) and items):
        raise ValueError("items must be a non-empty list of SKUs")
    items = [s.strip().upper() if isinstance(s, str) else s for s in items]
    unknown = [s for s in items if s not in SKUS]
    if unknown:
        raise ValueError(f"unknown SKU(s) {unknown}; catalogue is {sorted(SKUS)}")
    if len(set(items)) != len(items):
        raise ValueError(f"each slot stocks one unit (STOCK_PER_SKU={STOCK_PER_SKU}); duplicate SKU in {items}")
    return oid, items

def classify(rgb):
    """Deterministic colour check on the QC pad ROI. Returns (colour, confidence, pixel_counts)."""
    cx, cy, h = ROI
    a = rgb[cy-h:cy+h, cx-h:cx+h].astype(np.float32) / 255
    mx, mn = a.max(2), a.min(2)
    s, d = (mx - mn) / np.maximum(mx, 1e-6), np.maximum(mx - mn, 1e-6)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    hue = np.where(mx == r, ((g - b) / d) % 6, np.where(mx == g, (b - r) / d + 2, (r - g) / d + 4)) * 60
    bg = np.median(np.concatenate([mx[0], mx[-1], mx[:, 0], mx[:, -1]]))   # ROI border = pad brightness
    masks = {"white": (s < 0.12) & (mx > bg + 0.12),
             "yellow": (s > 0.45) & (mx > 0.45) & (hue > 35) & (hue < 70),
             "blue": (s > 0.45) & (mx > 0.35) & (hue > 200) & (hue < 250),
             "red": (s > 0.45) & (mx > 0.35) & ((hue < 15) | (hue > 340))}
    counts = {k: int(m.sum()) for k, m in masks.items()}
    best = max(counts, key=counts.get)
    if counts[best] < 25:
        return "empty", 1.0, counts
    return best, round(counts[best] / sum(counts.values()), 3), counts

def annotate(rgb, v, path):
    """Evidence frame: ROI box + verdict banner, green for PASS and red for HOLD."""
    from PIL import Image, ImageDraw
    im = Image.fromarray(rgb); dr = ImageDraw.Draw(im)
    col, (cx, cy, h) = ((22, 163, 74) if v["match"] else (220, 38, 38)), ROI
    dr.rectangle([cx-h-4, cy-h-4, cx+h+4, cy+h+4], outline=col, width=3)
    dr.rectangle([0, 0, im.width, 26], fill=col)
    dr.text((8, 7), f"QC {'PASS' if v['match'] else 'HOLD'}  expected={v['expected']}  "
                    f"seen={v['item_in_tote']}  conf={v['confidence']}", fill=(255, 255, 255))
    im.save(path, quality=90)

class Physics:
    """MuJoCo on the Cyberwave-exported scene: real contacts, grasping and the overhead camera."""
    def __init__(self, viewer, realtime):
        import mujoco
        self.mj, self.realtime = mujoco, realtime
        self.m = mujoco.MjModel.from_xml_path(str(HERE / "scene" / "mujoco_scene.xml")); self.d = mujoco.MjData(self.m)
        A = ARM_ID.replace("-", "") + "___"
        self.act = [mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_ACTUATOR, f"{A}{i}") for i in range(1, 7)]
        self.cam = CAM_ID.replace("-", "") + "__color_camera"
        self.ren = mujoco.Renderer(self.m, 360, 640)
        self.view = __import__("mujoco.viewer", fromlist=["viewer"]).launch_passive(self.m, self.d) if viewer else None

    def hold(self, q, secs):
        """Drive the position actuators toward q (degrees) for secs of simulated time."""
        self.d.ctrl[self.act] = np.radians([q[f"_{i}"] for i in range(1, 7)])
        t0 = time.time()
        for _ in range(int(secs / self.m.opt.timestep)):
            self.mj.mj_step(self.m, self.d)
        if self.view: self.view.sync()
        if self.realtime: time.sleep(max(0.0, secs - (time.time() - t0)))   # pace to wall clock for the live view

    def frame(self):
        self.ren.update_scene(self.d, camera=self.cam); return self.ren.render()

    def where(self, slot):
        b = self.mj.mj_name2id(self.m, self.mj.mjtObj.mjOBJ_BODY, f"procedural__sku_{slot.lower()}__0")
        return self.d.xpos[b].copy()

class Packer:
    def __init__(self, phys, mirror, poses, audit):
        self.phys, self.mirror, self.audit = phys, mirror, audit
        self.P, self.G = poses["poses"], poses["gripper"]
        self.cur = {**self.P["home"], "_6": self.G["open"]}
        self.steps, self.dt = 20, 0.05                # 1 s per move, eased

    def _send(self, q, secs):
        if self.mirror is not None:
            try:
                self.mirror.set_joints(q, degrees=True)
            except Exception as e:                    # the mirror is a view; physics stays the source of truth
                self.audit.log("mirror", status="skip", reason=type(e).__name__); self.mirror = None
        self.phys.hold(q, secs)

    def move(self, pose, grip=None, dwell=0.0):
        target = {**self.cur, **self.P[pose]}
        if grip is not None:
            target["_6"] = self.G[grip]
        start = dict(self.cur)
        for i in range(1, self.steps + 1):
            s = 0.5 - 0.5 * math.cos(math.pi * i / self.steps)
            self._send({j: start[j] + (target[j] - start[j]) * s for j in target}, self.dt)
        for _ in range(int(dwell / 0.2)):
            self._send(target, 0.2)
        self.cur = target

    def grasp(self, src, item):
        self.move(f"above_{src}", grip="open");      self.audit.log("aim", item, at=src)
        self.move(f"mid_{src}"); self.move(f"at_{src}", dwell=0.4)
        self.move(f"at_{src}", grip="closed", dwell=0.6); self.audit.log("grip", item, at=src)
        self.move(f"mid_{src}"); self.move(f"above_{src}", dwell=0.2)

    def drop(self, dest, item, slot):
        self.move(f"above_{dest}", dwell=0.4); self.move(f"above_{dest}", grip="open", dwell=0.8)
        p = self.phys.where(slot); bx, by = BINS[dest]
        inside = bool(abs(p[0] - bx) < 0.06 and abs(p[1] - by) < 0.06)
        self.audit.log("place", item, into=dest, physics_truth="inside" if inside else "MISSED")

    def stage_on_qc(self, item):
        self.move("above_qc", dwell=0.2); self.move("place_qc", dwell=0.2)
        self.move("place_qc", grip="open", dwell=0.6); self.move("above_qc")
        self.move("park", dwell=0.6);              self.audit.log("stage_qc", item, arm="parked")

    def inspect(self, expected, n, slot):
        """Overhead frame of the QC pad -> {'item_in_tote', 'match', 'confidence'} + evidence frame."""
        rgb = self.phys.frame()
        colour, conf, counts = classify(rgb)
        v = {"expected": expected, "item_in_tote": COLOUR_TO_SKU[colour], "match": colour == SKUS[expected],
             "confidence": conf, "colour": colour, "pixels": counts}
        self.audit.dir.mkdir(parents=True, exist_ok=True)
        ev = self.audit.dir / f"{n:02d}_{slot}_{'pass' if v['match'] else 'hold'}.jpg"
        annotate(rgb, v, ev); v["evidence"] = str(ev.relative_to(HERE))
        self.audit.log("verify", expected, status="PASS" if v["match"] else "HOLD",
                       seen=v["item_in_tote"], conf=conf, evidence=v["evidence"])
        return v

def hold(cw, audit, v):
    """Governed autonomy: a mismatch stops the line until a human decides. Default (Enter/EOF) = NO."""
    print(f"\n{C['r']}  ✋ HOLD  order {audit.order_id}: expected {v['expected']}, camera sees "
          f"{v['item_in_tote']} (conf {v['confidence']}). Line stopped. {C['x']}")
    if cw is not None:
        try:
            cw.publish_alert(ARM_ID, f"TenMin HOLD {audit.order_id}", severity="warning", force=True,
                             description=f"Expected {v['expected']}, camera saw {v['item_in_tote']}",
                             metadata={"order_id": audit.order_id, "evidence": v["evidence"]})
            audit.log("alert", status="info", sent="cyberwave")
        except Exception as e:                   # the alert is a mirror; the terminal prompt is the gate
            audit.log("alert", status="skip", reason=type(e).__name__)
    try:
        approved = input(f"  Override and pack {v['item_in_tote']} anyway? [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        approved = False                          # no human at the keyboard = NO
    audit.log("human", v["expected"], status="info", decision="override" if approved else "reject")
    return approved

def main():
    ap = argparse.ArgumentParser(description="TenMin Twin dark-store packing cell")
    ap.add_argument("--order", required=True, help='JSON: {"order_id":"DEMO-1","items":["MILK","CHIPS"]}')
    ap.add_argument("--inject-error", action="store_true", help="pick the red decoy instead of the first item")
    ap.add_argument("--viewer", action="store_true", help="open the MuJoCo window (run with .venv/bin/mjpython)")
    ap.add_argument("--no-mirror", action="store_true", help="don't mirror motion to the Cyberwave twin")
    args = ap.parse_args()

    try:
        order_id, items = validate_order(args.order)
    except (ValueError, KeyError, TypeError) as e:
        print(f"{C['r']} REJECTED ORDER (no motion): {e} {C['x']}"); sys.exit(2)

    poses, cw, mirror = json.loads((HERE / "poses.json").read_text()), None, None
    if not args.no_mirror:
        load_dotenv()
        from cyberwave import Cyberwave       # imported late so bad orders fail fast
        cw = Cyberwave(environment_id=ENV_ID)
        cw.affect("playground")               # MUST precede any joint command: SDK default is "live"
        assert cw.config.runtime_mode != "live", "refusing to run: runtime resolved to live"
        mirror = cw.twin(twin_id=ARM_ID)
        print(f"\n{C['c']}▶ TenMin Twin  ·  live view (Simulate → Playground): {ENV_URL}{C['x']}\n")

    mode = "mujoco physics (cyberwave-exported scene)" + (" + cyberwave twin mirror" if mirror else "")
    audit = Audit(order_id, mode)
    audit.log("order", status="info", items=",".join(items), inject_error=args.inject_error)
    pk = Packer(Physics(args.viewer, realtime=bool(mirror or args.viewer)), mirror, poses, audit)
    verdicts, packed, rejected = [], [], []
    pk.move("home", grip="open", dwell=2.0); audit.log("home")
    for n, item in enumerate(items):
        for attempt in range(1, MAX_ATTEMPTS + 1):
            slot = DECOY if (args.inject_error and n == 0 and attempt == 1) else item
            if slot == DECOY:
                audit.log("inject_err", item, status="info", picking=DECOY)
            pk.grasp(slot, item); pk.stage_on_qc(item)
            v = pk.inspect(item, n, slot); v.update(attempt=attempt, picked_slot=slot); verdicts.append(v)
            if v["item_in_tote"] == "NOTHING":                   # grasp miss: nothing to reject, retry
                audit.log("grasp_miss", item, status="retry", attempt=attempt); continue
            if v["match"] or hold(cw, audit, v):
                pk.grasp("qc", item); pk.drop("tote", item, slot); packed.append(v["item_in_tote"]); break
            pk.grasp("qc", item); pk.drop("reject", item, slot); rejected.append(v["item_in_tote"])
            audit.log("re_pick", item, status="retry", attempt=attempt + 1)
        else:
            audit.log("escalate", item, status="HOLD", reason=f"{MAX_ATTEMPTS} attempts failed")
        pk.move("home", dwell=0.4)
    ok = sorted(packed) == sorted(items)
    summary = {"items_ordered": items, "packed": packed, "rejected": rejected, "verdicts": verdicts,
               "result": "packed + verified" if ok else "INCOMPLETE: needs human"}
    path = audit.write(summary)
    audit.log("done", status="PASS" if ok else "HOLD", result=summary["result"], audit=str(path.relative_to(HERE)))
    if pk.phys.view:
        time.sleep(3); pk.phys.view.close()

if __name__ == "__main__":
    main()
