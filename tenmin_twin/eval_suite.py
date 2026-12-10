#!/usr/bin/env python3
"""Reproducible evaluation of the packing cell, offline (no Cyberwave account needed).

Runs a fixed order matrix through tenmin.py: every ordered pair of SKUs, each once clean and once with
the red decoy injected, plus every single-item order. It then scores the camera verifier against two
independent references:
  * intent: did the arm actually pick the decoy on this attempt? (a decoy is the only wrong item)
  * physics: did MuJoCo put the cube in the bin the cell claims? (simulator ground truth)
Human HOLDs are answered "no" (stdin closed), which is the cell's safe default.

    python tenmin_twin/eval_suite.py            # about a minute on a laptop
"""
import itertools, json, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKUS = ["MILK", "CHIPS", "SOAP"]

def run(order_id, items, inject):
    order = json.dumps({"order_id": order_id, "items": items})
    cmd = [sys.executable, str(HERE / "tenmin.py"), "--no-mirror", "--order", order]
    subprocess.run(cmd + (["--inject-error"] if inject else []), stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    return json.loads((HERE / "audit" / f"{order_id}.json").read_text())

def main():
    cases = [(list(p), inj) for p in itertools.permutations(SKUS, 2) for inj in (False, True)]
    cases += [([s], False) for s in SKUS]
    t0, tally = time.time(), dict(orders=0, complete=0, checks=0, decoys=0, caught=0, false_alarms=0,
                                   places=0, physics_agree=0)
    for n, (items, inject) in enumerate(cases):
        rec = run(f"EVAL-{n:02d}", items, inject)
        s, tally["orders"] = rec["summary"], tally["orders"] + 1
        tally["complete"] += s["result"] == "packed + verified"
        for v in s["verdicts"]:
            tally["checks"] += 1
            if v["picked_slot"] == "WRONG":
                tally["decoys"] += 1; tally["caught"] += not v["match"]
            else:
                tally["false_alarms"] += not v["match"]
        for e in rec["events"]:
            if e["step"] == "place":
                tally["places"] += 1; tally["physics_agree"] += e["physics_truth"] == "inside"
        print(f"  EVAL-{n:02d} {'+'.join(items):<11} {'decoy' if inject else 'clean':<5} -> {s['result']}")
    tally["seconds"] = round(time.time() - t0, 1)
    print(f"\norders complete      {tally['complete']}/{tally['orders']}"
          f"\ndecoys caught        {tally['caught']}/{tally['decoys']}"
          f"\nfalse alarms         {tally['false_alarms']}/{tally['checks'] - tally['decoys']} correct picks"
          f"\nphysics agrees       {tally['physics_agree']}/{tally['places']} placements"
          f"\nwall time            {tally['seconds']} s")
    (HERE / "audit" / "EVAL-summary.json").write_text(json.dumps(tally, indent=2))
    ok = tally["caught"] == tally["decoys"] and not tally["false_alarms"] and tally["physics_agree"] == tally["places"]
    sys.exit(0 if ok else 1)

if __name__ == "__main__":
    main()
