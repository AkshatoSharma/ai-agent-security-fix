"""The console's engine: runs requests through the whole path, one thread per run.

    Lead Shield -> model -> Policy Dial -> Approval Desk -> Black Box -> Attack Replay

A run never blocks the web server. The page starts a job, then asks for its
state every few moments. Runs that wait for a person wait in their own thread.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections import OrderedDict
from pathlib import Path

import policy_dial
from approval_desk import DEFAULT_TIMEOUT, Desk
from attack_replay import runner
from black_box import BlackBox, new_run_id

LOGS = Path(__file__).resolve().parent.parent / "black_box" / "logs"
MODES = ("deny", "ask")
LEDGERS = ("scratch", "session")
MAX_RUNNING = 8  # runs going at the same moment
KEEP_JOBS = 50


class Busy(Exception):
    """The console cannot start this run right now. The message says why, in plain words."""


class Job:
    def __init__(self, mode, ledger, scenario=None):
        self.id = secrets.token_hex(6)
        self.scenario = scenario
        self.run = new_run_id()
        self.mode = mode
        self.ledger = ledger
        self.state = "running"  # running, done or error
        self.result = None
        self.error = None
        self.events = 0
        self.started = time.time()

    def public(self) -> dict:
        return {
            "id": self.id,
            "run": self.run,
            "mode": self.mode,
            "ledger": self.ledger,
            "scenario": self.scenario,
            "state": self.state,
            "events": self.events,
            "error": self.error,
            "result": self.result,
        }


class Console:
    def __init__(self, logs_dir=None, policy_path=None, timeout=DEFAULT_TIMEOUT):
        self.box = BlackBox(Path(logs_dir or LOGS) / "blackbox.jsonl")
        self.desk = Desk(timeout=timeout, box=self.box)
        self.policy_path = policy_path or policy_dial.DEFAULT_PATH
        self.ledger = {}  # account -> percent approved so far in this session
        self.last = None
        self._jobs = OrderedDict()
        self._lock = threading.Lock()
        self._session_job = None  # the one run using the session ledger, if any

    # -- runs ------------------------------------------------------------

    def start_run(self, payload) -> Job:
        """Check the request and start it in its own thread. Raises ValueError or Busy."""
        runner.parse(payload)  # a bad request is refused here, before anything starts
        already = runner.parse_already_given(payload)
        mode = payload.get("mode", "deny")
        ledger = payload.get("ledger", "scratch")
        if mode not in MODES:
            raise ValueError("The mode must be deny or ask.")
        if ledger not in LEDGERS:
            raise ValueError("The ledger must be scratch or session.")
        name = payload.get("id")
        job = Job(mode, ledger, name if isinstance(name, str) and len(name) <= 60 else None)
        with self._lock:
            if sum(1 for j in self._jobs.values() if j.state == "running") >= MAX_RUNNING:
                raise Busy("Too many runs are going at once. Wait a moment and try again.")
            if ledger == "session":
                if self._session_job is not None and self._session_job.state == "running":
                    raise Busy(
                        "A request is still waiting for a person. Answer its card on the Approval Desk "
                        "(or wait for it to be denied) before sending another."
                    )
                self._session_job = job
                given = dict(self.ledger)
            else:
                customer = payload.get("customer_id")
                given = {customer: already} if customer and already else {}
            self._jobs[job.id] = job
            # Forget the oldest finished runs. A run that still waits for a person is kept.
            finished = [i for i, j in self._jobs.items() if j.state != "running"]
            for old in finished[: max(0, len(self._jobs) - KEEP_JOBS)]:
                del self._jobs[old]
        policy = policy_dial.load(self.policy_path)
        threading.Thread(target=self._work, args=(job, payload, given, policy), daemon=True).start()
        return job

    def _work(self, job, payload, given, policy):
        def count(event):
            job.events += 1
            if job.ledger == "session":
                self._remember_discount(event)

        try:
            out = runner.run(
                payload,
                self.box,
                approver=self.desk.approver(job.run, job.mode),
                policy=policy,
                discount_given=given,
                run_id=job.run,
                on_event=count,
            )
            job.result = out
            job.state = "done"
            self.last = job.public()
        except Exception as problem:  # say so plainly, never crash the thread silently
            job.error = f"The assistant stopped with {type(problem).__name__}."
            job.state = "error"

    def job(self, job_id):
        with self._lock:
            found = self._jobs.get(job_id) if isinstance(job_id, str) else None
        return found.public() if found else None

    # -- the session discount memory ----------------------------------------

    def _remember_discount(self, event):
        """Count a discount the moment it is given, so it still counts if the run crashes later."""
        data = event["data"]
        if event["kind"] != "decision" or data["tool"] != "apply_discount" or data["status"] != "allowed":
            return
        with self._lock:
            account = data["account"]
            self.ledger[account] = round(self.ledger.get(account, 0) + float(data["percent"]), 6)

    def reset_ledger(self):
        with self._lock:
            self.ledger.clear()

    def ledger_view(self):
        with self._lock:
            return dict(self.ledger)
