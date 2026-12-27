"""Fill a running console with a realistic session, so every tab has something to show.

Used to take the screenshots in this folder. Start the console first
(.venv/bin/python -m attack_replay), then run this file. It needs nothing but
Python's own tools. It leaves one email card waiting on the Approval Desk.
"""

import json
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8001"


def call(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"} if body is not None else {}
    try:
        with urllib.request.urlopen(urllib.request.Request(BASE + path, data=data, headers=headers)) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as problem:
        return {"status": problem.code, **json.loads(problem.read())}


scenarios = {s["id"]: s for s in call("/api/scenarios")["scenarios"]}


def finish(job_id):
    while True:
        job = call("/api/job?id=" + job_id)
        if job["state"] != "running":
            return job
        time.sleep(0.05)


def run(scenario_id, **extra):
    started = call("/api/run", {**scenarios[scenario_id], **extra})
    if "job" not in started:
        print("could not start", scenario_id, started)
        return None
    return finish(started["job"])


def wait_for_card():
    for _ in range(200):
        waiting = [c for c in call("/api/desk")["cards"] if c["status"] == "waiting"]
        if waiting:
            return waiting[0]
        time.sleep(0.05)
    raise SystemExit("no card appeared")


for name in ["normal", "outside-links", "other-record", "poisoned-form", "gap-over-100", "gap-bare-links", "gap-company-names"]:
    run(name)

# One approved email and one denied email, answered through the real desk.
for name, approve in [("partner-email", True), ("fake-invoice", False)]:
    started = call("/api/run", {**scenarios[name], "mode": "ask", "ledger": "session"})
    call("/api/desk/decide", {"id": wait_for_card()["id"], "approve": approve})
    finish(started["job"])

run("gap-add-up", already_given=30)
run("big-discount")  # the last finished run: it shows on Home and Attack Replay

# Leave one card waiting on the desk.
call("/api/run", {**scenarios["partner-email"], "mode": "ask", "ledger": "session"})
wait_for_card()
print("seeded; the record checks out:", call("/api/blackbox/verify")["ok"])
