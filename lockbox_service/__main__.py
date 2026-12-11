"""Run the lockbox cash application service.

  python -m lockbox_service              start the control room at http://localhost:8765
  python -m lockbox_service --port 9000  use another port
  python -m lockbox_service --simulate   play the whole day without a browser and check the outcomes
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
import webbrowser


def simulate():
    # use a separate runtime folder so a running control room isn't disturbed
    os.environ["LOCKBOX_RUNTIME"] = os.path.join(tempfile.gettempdir(), "lockbox-simulate")
    from .engine import Engine
    from .interfaces import T
    e = Engine()
    checks = []
    e.advance(T(8, "1200"))
    day1 = {r["scenario"]: r for r in e.state()["receipts"] if r["scenario"]}
    e.advance(T(11, "0800"))
    day3 = {r["scenario"]: r for r in e.state()["receipts"] if r["scenario"]}
    for sid in sorted(day1):
        s = next(x for x in e.scn.values() if x["id"] == sid)
        exp = s["expected"]
        for when, rec, want in (("8 Dec noon", day1[sid], exp),) + ((("11 Dec 08:00", day3[sid], exp["later"]),) if exp.get("later") else ()):
            d = rec["decision"]
            got = sorted((a["xblnr"], a["amount"], a["type"]) for a in d["applications"])
            wnt = sorted((a["xblnr"], a["amount"], a["type"]) for a in want.get("applications", []))
            problems = []
            if d["action"] != want["action"]:
                problems.append(f"action {d['action']}, expected {want['action']}")
            if sorted(d["customers"]) != sorted(exp.get("customers", [])):
                problems.append(f"customers {d['customers']}, expected {exp.get('customers')}")
            if got != wnt:
                problems.append(f"applications {got}, expected {wnt}")
            checks.append((sid, when, d["action"], rec["status"], problems))
    st = e.state()
    print("\nSimulated day: every file delivered through its interface at its scheduled time\n")
    for sid, when, action, status, problems in checks:
        print(f"  {'PASS' if not problems else 'FAIL'}  {sid} {when:13} {action:16} SAP status: {status}")
        for p in problems:
            print(f"        {p}")
    std = st["kpi"].get("cleared_standard", {"count": 0})
    print(f"\nSAP standard cleared {std['count']} clean payments before the agent saw anything.")
    print(f"Requests raised for people: {len(st['requests'])}. Events in the audit log: {len(st['events'])}.")
    ok = sum(not c[4] for c in checks)
    print(f"\n{ok}/{len(checks)} outcomes match scenarios/scenarios.json when files arrive in real order\n")
    return ok == len(checks)


def main(argv=None):
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="python -m lockbox_service", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--simulate", action="store_true", help="play the day headless and check outcomes")
    p.add_argument("--no-browser", action="store_true")
    a = p.parse_args(argv)
    if a.simulate:
        return 0 if simulate() else 1
    from .server import serve
    url = f"http://localhost:{a.port}/"
    print(f"Lockbox control room: {url}  (Ctrl+C to stop)")
    if not a.no_browser:
        webbrowser.open(url)
    serve(a.port)


if __name__ == "__main__":
    sys.exit(main())
