#!/usr/bin/env python3
"""Packing-cell listener: waits for "TenMin ORDER <id>" alerts raised by the Cyberwave workflow
"TenMin: order to tote" and runs tenmin.py for each one. Start it, then from anywhere:
    ./order.sh DEMO-1 MILK,CHIPS
Extra flags are passed through to tenmin.py, e.g.  python order_listener.py --viewer --inject-error
"""
import os, subprocess, sys, time, warnings, json
from pathlib import Path

warnings.filterwarnings("ignore"); sys.stdout.reconfigure(line_buffering=True)
HERE = Path(__file__).resolve().parent
for line in (HERE / ".env").read_text().splitlines():
    if "=" in line and not line.lstrip().startswith("#"):
        k, v = line.split("=", 1); os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
from cyberwave import Cyberwave  # noqa: E402

ARM_ID = "a23ed7d8-7000-4ba8-af0e-f4d9ea509720"
arm = Cyberwave(environment_id="cc800fa5-6692-4a4f-8bbe-3b8bb9096209").twin(twin_id=ARM_ID)
py = str(Path(sys.executable).parent / ("mjpython" if "--viewer" in sys.argv else Path(sys.executable).name))
print("\033[36m▶ packing cell online: waiting for orders from Cyberwave workflow 'TenMin: order to tote'\033[0m")
while True:
    for alert in arm.alerts.list(status="active", limit=20):
        if not alert.name.startswith("TenMin ORDER "):
            continue
        order = {"order_id": alert.name.split("TenMin ORDER ", 1)[1].strip(),
                 "items": [s.strip().upper() for s in (alert.description or "").split(",") if s.strip()]}
        alert.acknowledge()                                  # claim it so a second listener can't double-pack
        print(f"\n\033[36m📦 order received via Cyberwave: {json.dumps(order)}\033[0m")
        code = subprocess.call([py, str(HERE / "tenmin.py"), "--order", json.dumps(order), *sys.argv[1:]])
        alert.resolve()
        print(f"\033[36m✔ order {order['order_id']} finished (exit {code}); waiting for the next order\033[0m")
    time.sleep(2)
