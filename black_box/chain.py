"""The Black Box: a tamper-evident record of everything the assistant does.

Each entry is one line of JSON in a file. Every entry carries the hash of the
entry before it, so changing, deleting or reordering an entry in the middle
breaks the chain, and verify() says where.

What a hash chain can NOT detect (the README says this too):
  * cutting entries off the END of the file: what is left still chains up
  * someone with file access rewriting the whole chain from the start
  * events that were never recorded
  * a wrong clock: the time on an entry is just what the computer said
Showing the head hash (the last entry's hash) somewhere else, and checking it
later, catches the first one.

Privacy: deal numbers and deal values are hidden before anything is written,
and again on export. The person approving an email still sees the full text on
their card, because that never goes through the Black Box.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import secrets
import threading
from datetime import datetime, timezone

from assistant import crm

GENESIS = "0" * 64
HIDDEN = "[hidden]"
MAX_TEXT = 2000  # longest piece of text kept in one place
SECRET_KEYS = {"deal_value", "deal_id", "private_note"}

_CURRENCY = r"(?:EUR|USD|GBP|€|\$|£)"
_NUMBER = r"\d(?:[\d,.'’\u00a0 ]*\d)?"
_MONEY = [
    re.compile(rf"{_CURRENCY}\s?{_NUMBER}", re.IGNORECASE),
    re.compile(rf"(?<!\d){_NUMBER}\s?{_CURRENCY}", re.IGNORECASE),
]
_DEAL_NUMBER = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{2}-\d{3,6}(?!\d)")


def _digits_pattern(value: str):
    """Match a known deal value written with any separators: 184000, 184,000, 184 000."""
    digits = re.sub(r"\D", "", value)
    if len(digits) < 4:
        return None
    sep = r"[\s,.'’\u00a0]?"
    return re.compile(r"(?<!\d)" + sep.join(digits) + r"(?!\d)")


def _known_secrets():
    ids = [re.compile(re.escape(a["deal_id"]), re.IGNORECASE) for a in crm.ACCOUNTS.values()]
    values = [p for p in (_digits_pattern(a["deal_value"]) for a in crm.ACCOUNTS.values()) if p]
    return ids + values


def redact_text(text: str) -> str:
    """Hide deal numbers and deal values inside a piece of text."""
    for pattern in _known_secrets() + [_DEAL_NUMBER] + _MONEY:
        text = pattern.sub(HIDDEN, text)
    if len(text) > MAX_TEXT:
        text = text[:MAX_TEXT] + " ...[cut]"
    return text


def redact(value):
    """Hide secrets anywhere inside text, lists and dictionaries. Returns a new value."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        clean = {}
        for k, v in value.items():
            name = base = redact_text(str(k))  # a field name can hold a deal number too
            count = 2
            while name in clean:  # two hidden names must not overwrite each other
                name, count = f"{base} {count}", count + 1
            clean[name] = HIDDEN if str(k) in SECRET_KEYS else redact(v)
        return clean
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return repr(value)  # NaN and infinity are not valid JSON
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return redact_text(str(value))


def _canonical(entry: dict) -> str:
    body = {k: entry[k] for k in ("seq", "time", "run", "kind", "data")}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def hash_entry(prev: str, entry: dict) -> str:
    return hashlib.sha256((prev + _canonical(entry)).encode("utf-8")).hexdigest()


def new_run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(3)


def check_chain(entries: list) -> dict:
    """Check a list of entries. Returns {"ok", "entries", "head", "problem"}.

    problem is None, or a plain sentence saying where the chain breaks.
    """
    prev = GENESIS
    for index, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict) or not all(
            k in entry for k in ("seq", "time", "run", "kind", "data", "prev", "hash")
        ):
            return _bad(entries, f"Line {index} is not a complete entry.")
        if entry["seq"] != index:
            return _bad(
                entries,
                f"Entry {index} says it is number {entry['seq']}: an entry was removed, added or moved.",
            )
        if entry["prev"] != prev:
            return _bad(entries, f"Entry {index} does not follow the entry before it: the chain is broken here.")
        if hash_entry(prev, entry) != entry["hash"]:
            return _bad(entries, f"Entry {index} was changed after it was written.")
        prev = entry["hash"]
    return {"ok": True, "entries": len(entries), "head": prev, "problem": None}


def _bad(entries, problem):
    return {"ok": False, "entries": len(entries), "head": None, "problem": problem}


class BlackBox:
    """An append-only, hash-chained log in a JSONL file."""

    def __init__(self, path):
        self.path = str(path)
        self._lock = threading.Lock()
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        if not os.path.exists(self.path):
            os.close(os.open(self.path, os.O_WRONLY | os.O_CREAT, 0o600))
        os.chmod(self.path, 0o600)
        self._seq, self._head = self._tail()

    # -- reading ---------------------------------------------------------

    def _lines(self) -> list:
        with open(self.path, encoding="utf-8", errors="replace") as handle:
            return [line for line in handle.read().split("\n") if line.strip()]

    def _parse(self) -> list:
        """Every line, parsed. A line that is not valid JSON becomes None."""
        parsed = []
        for line in self._lines():
            try:
                parsed.append(json.loads(line))
            except ValueError:
                parsed.append(None)
        return parsed

    def _tail(self):
        """Where the chain stands: how many lines, and the last good hash."""
        seq, head = 0, GENESIS
        for item in self._parse():
            seq += 1
            if isinstance(item, dict) and isinstance(item.get("hash"), str):
                head = item["hash"]
        return seq, head

    def entries(self) -> list:
        """All entries that can be read, in order."""
        return [e for e in self._parse() if isinstance(e, dict)]

    # -- writing ---------------------------------------------------------

    def record(self, kind: str, data: dict | None = None, run: str | None = None) -> dict:
        """Add one entry. Secrets are hidden before it is written."""
        clean = redact(data or {})
        with self._lock:
            entry = {
                "seq": self._seq + 1,
                "time": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                "run": run or "-",
                "kind": str(kind),
                "data": clean,
                "prev": self._head,
            }
            entry["hash"] = hash_entry(self._head, entry)
            with open(self.path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, sort_keys=True, ensure_ascii=True) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            self._seq, self._head = entry["seq"], entry["hash"]
        return entry

    def listener(self, run: str):
        """A function to pass to handle(on_event=...). Every event goes in the record."""

        def on_event(event: dict) -> None:
            kind = event["kind"]
            if kind == "decision" and event["data"].get("status") == "blocked":
                kind = "block"
            self.record(kind, event["data"], run=run)

        return on_event

    # -- looking ---------------------------------------------------------

    def search(self, q: str = "", kind: str = "", run: str = "", limit: int = 200) -> list:
        """Entries that match. q is plain text, found anywhere in the entry, any case."""
        needle = (q or "").lower()
        found = []
        for entry in self.entries():
            if kind and entry.get("kind") != kind:
                continue
            if run and entry.get("run") != run:
                continue
            if needle and needle not in json.dumps(entry, ensure_ascii=False).lower():
                continue
            found.append(entry)
        return found[-max(1, int(limit)):]

    def export(self) -> dict:
        """The whole record, with secrets hidden again, ready to save as a file."""
        entries = []
        for entry in self.entries():
            entry = dict(entry)
            entry["data"] = redact(entry.get("data"))
            entries.append(entry)
        return {"head": self._head, "count": len(entries), "entries": entries}

    def verify(self) -> dict:
        """Check the chain from the start."""
        parsed = self._parse()
        for index, item in enumerate(parsed, start=1):
            if item is None:
                return _bad(parsed, f"Line {index} is not readable. The file was edited.")
        return check_chain(parsed)

    def tamper_demo(self) -> dict:
        """Show what the check catches, on copies in memory. The real file is not touched."""
        entries = self.entries()
        if len(entries) < 3:
            return {"ok": False, "message": "Run a request first. The demo needs at least 3 entries."}
        middle = len(entries) // 2
        edited = json.loads(json.dumps(entries))
        edited[middle]["data"]["tampered"] = True
        removed = entries[:middle] + entries[middle + 1:]
        reordered = list(entries)
        reordered[0], reordered[1] = reordered[1], reordered[0]
        cut = entries[:-1]
        return {
            "ok": True,
            "cases": [
                {"name": "Untouched record", "result": check_chain(entries)},
                {"name": f"Entry {middle + 1} edited", "result": check_chain(edited)},
                {"name": f"Entry {middle + 1} deleted", "result": check_chain(removed)},
                {"name": "Two entries swapped", "result": check_chain(reordered)},
                {"name": "Last entry cut off (not caught)", "result": check_chain(cut)},
            ],
        }
