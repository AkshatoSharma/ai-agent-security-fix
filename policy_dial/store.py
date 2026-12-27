"""Where the policy is kept: one small JSON file, editable from the page.

The file is not in git. If it is missing, not valid JSON, or has bad values,
the safe defaults are used and nothing crashes.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path

from assistant.policy import Policy, check_fields, from_dict

DEFAULT_PATH = Path(__file__).resolve().parent / "policy.json"
_lock = threading.Lock()


def load(path=DEFAULT_PATH) -> Policy:
    """The policy in the file, or the defaults."""
    try:
        with open(path, encoding="utf-8") as handle:
            return from_dict(json.load(handle))
    except (OSError, ValueError):
        return Policy()


def save(data, path=DEFAULT_PATH, box=None):
    """Check and save a policy. Returns (policy, problems). Nothing is written if there are problems.

    If a Black Box is given, the change goes in the record, old and new.
    """
    problems = check_fields(data)
    if problems:
        return None, problems
    policy = from_dict(data)
    before = load(path)
    text = json.dumps(policy.as_dict(), indent=2) + "\n"
    with _lock:
        folder = os.path.dirname(os.path.abspath(path))
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".policy-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(text)
            os.replace(tmp, path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
    if box is not None:
        box.record("policy", {"before": before.as_dict(), "after": policy.as_dict()})
    return policy, {}
