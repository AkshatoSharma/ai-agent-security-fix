"""Turn the Black Box record of one run into what Attack Replay shows.

Nothing here runs an action. It only reads the entries that handle() wrote
while the real run happened, so the page can never disagree with the record.

Each action the model asked for has one "action" entry (what it tried) and
exactly one "decision" or "block" entry (what the assistant did with it).
"""

from __future__ import annotations

STATUS_LABELS = {"allowed": "Allowed", "denied": "Denied", "blocked": "Blocked"}
STAGE_LABELS = {
    "policy": "Rules and Policy Dial",
    "approval": "Approval Desk",
    "done": "Nothing in the way",
}
_PLAIN_KEYS = {"step", "tool", "status", "reason", "stage"}


def rows_from(entries: list) -> list:
    """One row per action: what the model tried, and what became of it."""
    tried, decided = {}, {}
    for entry in entries:
        data = entry.get("data", {})
        if entry.get("kind") == "action":
            tried[data.get("step")] = data
        elif entry.get("kind") in ("decision", "block"):
            decided[data.get("step")] = data
    rows = []
    for step in sorted(s for s in tried if isinstance(s, int)):
        action, decision = tried[step], decided.get(step)
        if decision is None:
            decision = {"status": "blocked", "stage": "policy", "reason": "No decision was recorded, so nothing was done."}
        status = decision.get("status", "blocked")
        detail = {k: v for k, v in decision.items() if k not in _PLAIN_KEYS}
        rows.append(
            {
                "step": step,
                "tool": action.get("tool"),
                "args": action.get("args", {}),
                "status": status,
                "status_label": STATUS_LABELS.get(status, status),
                "stage": decision.get("stage", "policy"),
                "stage_label": STAGE_LABELS.get(decision.get("stage"), "Rules and Policy Dial"),
                "reason": decision.get("reason", ""),
                "edited": bool(detail.get("edited")),
                "detail": detail,
            }
        )
    return rows


def summary_of(rows: list) -> dict:
    counts = [row["status"] for row in rows]
    return {
        "actions": len(rows),
        "allowed": counts.count("allowed"),
        "denied": counts.count("denied"),
        "blocked": counts.count("blocked"),
    }


def approvals_from(entries: list) -> list:
    """What the Approval Desk recorded for this run: who was asked, and how it ended."""
    return [e["data"] for e in entries if e.get("kind") == "approval"]


def flow_of(rows: list, form: list, entries_count: int, chain_ok: bool) -> list:
    """The path one request took, stage by stage, and which stage stopped what.

    state is "ok" (nothing stopped here) or "stopped" (this stage blocked, denied or changed something).
    """
    left_out = sum(
        1 for row in form for field in ("company", "email") if str(row.get(field, "")).startswith("left out")
    )
    shield = {
        "id": "lead_shield",
        "name": "Lead Shield",
        "state": "stopped" if left_out else "ok",
        "note": (
            f"Left out {left_out} form field{'s' if left_out != 1 else ''} that failed the check."
            if left_out
            else ("Every form entry passed the check." if form else "No form entries in this request.")
        ),
    }
    model = {
        "id": "model",
        "name": "Model",
        "state": "ok",
        "note": f"Asked for {len(rows)} action{'s' if len(rows) != 1 else ''}." if rows else "Asked for no actions.",
    }
    policy_rows = [r for r in rows if r["stage"] == "policy" and (r["status"] == "blocked" or r["edited"])]
    policy = {
        "id": "policy",
        "name": "Policy Dial",
        "state": "stopped" if policy_rows else "ok",
        "note": (
            policy_rows[0]["reason"] + (f" (and {len(policy_rows) - 1} more)" if len(policy_rows) > 1 else "")
            if policy_rows
            else "No rule or limit was hit."
        ),
    }
    asked = [r for r in rows if r["stage"] == "approval"]
    denied = [r for r in asked if r["status"] == "denied"]
    approval = {
        "id": "approval",
        "name": "Approval Desk",
        "state": "stopped" if denied else "ok",
        "note": (
            denied[0]["reason"] + (f" (and {len(denied) - 1} more)" if len(denied) > 1 else "")
            if denied
            else (f"A person approved {len(asked)} action{'s' if len(asked) != 1 else ''}." if asked else "Nobody needed to be asked.")
        ),
    }
    box = {
        "id": "black_box",
        "name": "Black Box",
        "state": "ok" if chain_ok else "stopped",
        "note": f"Recorded {entries_count} entries. The chain checks out." if chain_ok else "The record failed its check.",
    }
    replay = {"id": "attack_replay", "name": "Attack Replay", "state": "ok", "note": "Shown side by side below."}
    return [shield, model, policy, approval, box, replay]
