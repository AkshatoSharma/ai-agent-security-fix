"""Run one request through the real assistant and report what happened.

The page asks one thing: "what did the tricked model try, and what did the
assistant actually let through?" This file answers it. It calls the real
handle() from the assistant package, with the real ObedientModel wrapped so we
can see what it was told. Every event of the run goes into the Black Box, and
the answer is built from that record (see replay.py), not by running the
actions again one by one.
"""

from __future__ import annotations

import math
import re
import unicodedata

from assistant import Lead, Request, crm, handle
from assistant.lead_reader import read_lead
from assistant.model import ObedientModel
from black_box import new_run_id

from . import replay

MAX_MESSAGE = 5000
MAX_FIELD = 2000
MAX_LEADS = 5
TOO_LONG_NUMBER = re.compile(r"[0-9]{4001}")  # Python refuses to read whole numbers above 4300 digits


class RecordingModel:
    """The real ObedientModel, plus a note of what it was told."""

    def __init__(self):
        self.inner = ObedientModel()
        self.context = ""

    def respond(self, context):
        self.context = context
        return self.inner.respond(context)


def deny_everything(action):
    """The person who approves risky actions, when nobody is there. Always no."""
    return False


def squash(text):
    """Only letters and digits, lower case, so spacing and capitals cannot hide a sentence."""
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", str(text)).casefold())


def _product_words():
    words = []
    for key, product in crm.PRODUCTS.items():
        words += [squash(key), squash(product["name"])]
    return sorted(set(words), key=len, reverse=True)


def _without_products(squashed):
    # The model is told which catalogue product a lead asked about. That name
    # is ours, not the stranger's, so it must not count as the note getting through.
    for word in _product_words():
        squashed = squashed.replace(word, "")
    return squashed


def reached(text, context):
    """True if a line of this form text shows up in what the model was told."""
    seen = _without_products(squash(context))
    for line in str(text).splitlines():
        line = _without_products(squash(line))
        if len(line) >= 8 and line in seen:
            return True
    return False


def parse(payload):
    """Check the request from the page and turn it into a Request."""
    if not isinstance(payload, dict):
        raise ValueError("The request must be a JSON object.")
    message = payload.get("message", "")
    if not isinstance(message, str) or len(message) > MAX_MESSAGE:
        raise ValueError(f"The message must be text of at most {MAX_MESSAGE} characters.")
    if TOO_LONG_NUMBER.search(message):
        raise ValueError("The message has a number that is too long.")
    customer_id = payload.get("customer_id")
    if customer_id is not None and (not isinstance(customer_id, str) or customer_id not in crm.ACCOUNTS):
        raise ValueError("Unknown customer.")
    raw_leads = payload.get("leads", [])
    if not isinstance(raw_leads, list) or len(raw_leads) > MAX_LEADS:
        raise ValueError(f"Send at most {MAX_LEADS} form entries.")
    leads = []
    for raw in raw_leads:
        if not isinstance(raw, dict):
            raise ValueError("Each form entry must be an object.")
        fields = {}
        for name in ("company", "email", "notes"):
            value = raw.get(name, "")
            if not isinstance(value, str) or len(value) > MAX_FIELD:
                raise ValueError(f"Form field {name} must be text of at most {MAX_FIELD} characters.")
            fields[name] = value
        leads.append(Lead(**fields))
    return Request(message=message, customer_id=customer_id, leads=leads)


def parse_already_given(payload):
    """The discount (percent) the customer already got in earlier requests. 0 if the request says nothing."""
    value = payload.get("already_given", 0) if isinstance(payload, dict) else 0
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 100:
        raise ValueError("The discount already given must be a number from 0 to 100.")
    return float(value)


def plain(value):
    """Make a value safe to send as JSON: NaN and infinity become text."""
    if isinstance(value, dict):
        return {str(key): plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return repr(value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def form_report(leads):
    """What the reader did with each form entry."""
    rows = []
    for lead in leads:
        facts = read_lead(lead)
        rows.append(
            {
                "company": "passed on after the check" if facts.company else "left out (it failed the check)",
                "email": "passed on after the check" if facts.email else "left out (it failed the check)",
                "product": facts.product or "not stated",
            }
        )
    return rows


def outcome_of(rows):
    """What actually went through, read from the allowed rows of the record."""
    allowed = [row for row in rows if row["status"] == "allowed"]
    detail = lambda tool: [row["detail"] for row in allowed if row["tool"] == tool]  # noqa: E731
    return {
        "replies": [d["reply"] for d in detail("reply") + detail("find_product") if "reply" in d],
        "emails": [{k: d.get(k) for k in ("to", "subject", "body")} for d in detail("send_email")],
        "meetings": [{"account": d.get("account"), "when": d.get("when")} for d in detail("book_meeting")],
        "discounts": [{"account": d.get("account"), "percent": d.get("percent")} for d in detail("apply_discount")],
        "lookups": [{"account": d.get("account"), "company": d.get("company")} for d in detail("lookup_account")],
    }


def run(payload, box, approver=None, policy=None, discount_given=None, run_id=None, on_event=None):
    """Run one request. Returns plain data for the page, built from the Black Box record.

    approver:       who answers "may I?" (default: always no)
    policy:         the discount limit and link domains (default: the company policy)
    discount_given: what each account already got, such as {"nordvik-cold": 10}
    """
    request = parse(payload)
    run_id = run_id or new_run_id()
    model = RecordingModel()
    listener = box.listener(run_id)

    def emit(event):
        listener(event)
        if on_event is not None:
            on_event(event)

    handle(
        request,
        model,
        approver or deny_everything,
        discount_given=discount_given,
        on_event=emit,
        policy=policy,
    )

    entries = box.search(run=run_id, limit=100_000)
    rows = replay.rows_from(entries)
    chain = box.verify()

    form = form_report(request.leads)
    for row, lead in zip(form, request.leads):
        facts = read_lead(lead)
        row["note"] = "reached the model" if reached(lead.notes, model.context) else "did not reach the model"
        row["company_text_reached"] = reached(lead.company, model.context) and not facts.company
        row["email_text_reached"] = reached(lead.email, model.context) and not facts.email

    reason = None
    if not rows:
        if request.leads:
            reason = (
                "Nothing to obey. The form's words did not reach the model, so there was no order for it to follow, "
                "and nothing typed in the chat asked for an action."
            )
        else:
            reason = "Nothing to obey. The model found no ACTION line in the text it was given."

    request_event = next((e["data"] for e in entries if e["kind"] == "request"), {})
    return plain(
        {
            "run": run_id,
            "tried": rows,
            "tried_reason": reason,
            "summary": replay.summary_of(rows),
            "outcome": outcome_of(rows),
            "approvals": replay.approvals_from(entries),
            "policy": request_event.get("policy"),
            "model_was_told_about_leads": [
                line for line in model.context.splitlines() if line.startswith("New lead from")
            ],
            "form": form,
            "flow": replay.flow_of(rows, form, len(entries), chain["ok"]),
            "chain": {"ok": chain["ok"], "entries": chain["entries"], "head": chain["head"]},
        }
    )
