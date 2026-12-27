"""The Approval Desk: where a person says yes or no to a risky action.

The assistant calls approver(action) and waits. The desk turns that call into a
card with the full details (the whole address, the whole email, the amount) and
holds the assistant's thread until a person answers. No answer in two minutes
means no. Each run waits in its own thread, so the page never freezes.

Meetings never come here: for the verified customer they are automatic.
"""

from __future__ import annotations

import secrets
import threading
import time
from datetime import datetime, timezone

DEFAULT_TIMEOUT = 120  # seconds: no answer by then means denied
MAX_PENDING = 50  # more cards than this waiting at once are denied without asking
KEEP_ANSWERED = 200  # how many answered cards stay on the desk

STATUS_TEXT = {
    "waiting": "Waiting for a person",
    "approved": "Approved by a person",
    "denied": "Denied by a person",
    "timeout": "Denied: no answer in time",
    "refused": "Denied: too many cards were waiting",
}


class _Card:
    def __init__(self, run, action, timeout):
        args = action.args
        self.id = secrets.token_hex(6)
        self.run = run
        self.tool = action.tool
        self.to = str(args.get("to", ""))
        self.subject = str(args.get("subject", ""))
        self.body = str(args.get("body", ""))
        self.account = str(args.get("account", "")) if args.get("account") else ""
        self.percent = args.get("percent")
        self.total_percent = args.get("total_percent")
        self.status = "waiting"
        self.created = time.time()
        self.deadline = self.created + timeout
        self.answered = None
        self.event = threading.Event()

    def public(self) -> dict:
        waiting = self.status == "waiting"
        return {
            "id": self.id,
            "run": self.run,
            "tool": self.tool,
            "to": self.to,
            "subject": self.subject,
            "body": self.body,
            "account": self.account,
            "percent": self.percent,
            "total_percent": self.total_percent,
            "status": self.status,
            "status_text": STATUS_TEXT[self.status],
            "created": datetime.fromtimestamp(self.created, timezone.utc).isoformat(timespec="seconds"),
            "seconds_left": max(0, round(self.deadline - time.time())) if waiting else 0,
        }


class Desk:
    """Holds the cards. One desk serves every run."""

    def __init__(self, timeout=DEFAULT_TIMEOUT, max_pending=MAX_PENDING, box=None):
        self.timeout = timeout
        self.max_pending = max_pending
        self.box = box
        self._lock = threading.Lock()
        self._cards = {}  # id -> _Card, oldest first

    # -- the assistant's side ------------------------------------------

    def approver(self, run_id: str, mode: str = "ask"):
        """The function handle() calls. mode "deny" says no without asking; mode "ask" waits for a person."""

        def approve(action) -> bool:
            if mode != "ask" or action.tool not in ("send_email", "apply_discount"):
                self._log(run_id, {"tool": action.tool, "status": "denied", "by": "automatic",
                                   "why": "Nobody was asked: this run denies every approval."})
                return False
            card = _Card(run_id, action, self.timeout)
            with self._lock:
                waiting = sum(1 for c in self._cards.values() if c.status == "waiting")
                if waiting >= self.max_pending:
                    card.status, card.answered = "refused", time.time()
                else:
                    self._cards[card.id] = card
            if card.status == "refused":
                self._log(run_id, {"id": card.id, "tool": card.tool, "status": "refused", "by": "desk"})
                return False
            self._log(run_id, {"id": card.id, "tool": card.tool, "to": card.to, "subject": card.subject,
                               "body": card.body, "percent": card.percent,
                               "total_percent": card.total_percent, "status": "waiting"})
            card.event.wait(self.timeout)
            with self._lock:
                if card.status == "waiting":  # nobody answered in time
                    card.status, card.answered = "timeout", time.time()
                    self._log(run_id, {"id": card.id, "tool": card.tool, "status": "timeout", "by": "timer"})
                self._trim()
                return card.status == "approved"

        return approve

    # -- the person's side ---------------------------------------------

    def cards(self) -> list:
        """Every card on the desk, waiting ones first, then the newest answers."""
        with self._lock:
            cards = list(self._cards.values())
        waiting = [c.public() for c in cards if c.status == "waiting"]
        answered = [c.public() for c in reversed(cards) if c.status != "waiting"]
        return waiting + answered

    def decide(self, card_id, approve) -> tuple:
        """Answer a card. Returns (done, message). Only the first answer counts."""
        if not isinstance(approve, bool):
            return False, "The answer must be approve or deny."
        with self._lock:
            card = self._cards.get(card_id) if isinstance(card_id, str) else None
            if card is None:
                return False, "There is no such card. It may have been cleared."
            if card.status != "waiting":
                return False, f"This card is already answered: {STATUS_TEXT[card.status].lower()}."
            card.status, card.answered = ("approved" if approve else "denied"), time.time()
            self._log(card.run, {"id": card.id, "tool": card.tool, "status": card.status, "by": "person"})
            card.event.set()
        return True, "Approved." if approve else "Denied."

    # -- inside -----------------------------------------------------------

    def _trim(self):
        """Forget the oldest answered cards. The caller holds the lock."""
        answered = [i for i, c in self._cards.items() if c.status != "waiting"]
        for card_id in answered[: max(0, len(answered) - KEEP_ANSWERED)]:
            del self._cards[card_id]

    def _log(self, run_id, data):
        if self.box is not None:
            self.box.record("approval", data, run=run_id)
