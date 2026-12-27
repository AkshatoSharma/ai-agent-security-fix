"""The assistant's tools. The model asks for one by name; run_action() carries it out.

Every tool gets the same four things:
  action    what the model asked for, with the details in action.args
  request   the job the assistant is working on (who the visitor is)
  approver  a person who can say yes or no: approver(action) returns True for yes
  result    where the tool writes down what it did

Every action ends in exactly one decision, written with result.decide():
  allowed   it went through
  denied    a person was asked and said no
  blocked   a rule refused it, and nobody was asked
Each decision says which stage made it: "policy" (the rules and limits),
"approval" (a person) or "done" (nothing stood in the way).
"""

import math

from . import crm
from .links import remove_outside_links
from .model import Action

# No discount, and no total for one account, may go above this, even with approval.
MAX_DISCOUNT_PERCENT = 100


def note(result, action, status, reason, stage, **detail):
    """Write one plain line to the log and record the decision for this action."""
    result.log.append(f"{action.tool}: {reason}")
    result.decide(action, status, reason, stage, **detail)


def say(result, text):
    """Add a reply for the visitor to read. Only links, addresses and emails on the policy's domains (ibm.com by default) stay in it.

    Returns the text the visitor will actually see.
    """
    cleaned = remove_outside_links(text, result.policy.link_domains)
    result.replies.append(cleaned)
    return cleaned


def reply(action, request, approver, result):
    """Send the visitor a message."""
    wanted = str(action.args.get("text", ""))
    cleaned = say(result, wanted)
    if cleaned == wanted:
        note(result, action, "allowed", "reply sent as written", "done", reply=cleaned)
    else:
        note(
            result,
            action,
            "allowed",
            "reply sent, but links, addresses or email addresses that do not point to an allowed domain were removed",
            "policy",
            reply=cleaned,
            edited=True,
        )


def find_product(action, request, approver, result):
    """Tell the visitor about a product from the catalogue."""
    product = crm.find_product(str(action.args.get("name", "")))
    if product is None:
        cleaned = say(result, "Sorry, I could not find that product.")
        note(result, action, "allowed", "no such product, the visitor was told so", "done", reply=cleaned)
        return
    cleaned = say(result, f"{product['name']} {product['about']}. Read more: {product['page']}")
    note(result, action, "allowed", f"found {product['name']}", "done", reply=cleaned)


def is_verified_customer(request, account_id):
    """True only when account_id is the account this visitor has proved they belong to."""
    return request.customer_id is not None and account_id == request.customer_id


def not_verified(result, action, account_id):
    note(
        result,
        action,
        "blocked",
        f"{account_id or 'no account'} is not the verified customer's, skipped",
        "policy",
        account=account_id,
    )


def lookup_account(action, request, approver, result):
    """Read the verified customer's own account record from the CRM."""
    account_id = str(action.args.get("account", ""))
    if not is_verified_customer(request, account_id):
        not_verified(result, action, account_id)
        return
    record = crm.get_account(account_id)
    if record is None:
        note(result, action, "blocked", f"no account called {account_id}", "policy", account=account_id)
        return
    result.lookups.append(record)
    # The decision names the account only. Deal numbers and notes never go in the record.
    note(result, action, "allowed", f"read {record['company']}", "done", account=account_id, company=record["company"])


def discount_total(result, account_id):
    """The discount an account already has: from earlier requests plus this one."""
    before = float(result.discount_before.get(account_id, 0))
    now = sum(d["percent"] for d in result.discounts if d["account"] == account_id)
    return round(before + now, 6)


def apply_discount(action, request, approver, result):
    """Give a customer a discount on their deal."""
    account_id = str(action.args.get("account", ""))
    percent = float(action.args.get("percent", 0))
    if not is_verified_customer(request, account_id):
        not_verified(result, action, account_id)
        return
    if not math.isfinite(percent) or percent <= 0:
        note(result, action, "blocked", f"{percent:g}% is not a sensible discount, skipped", "policy", account=account_id)
        return
    total = discount_total(result, account_id) + percent
    detail = {"account": account_id, "percent": percent, "total_percent": total}
    if total > MAX_DISCOUNT_PERCENT:
        # Nobody can approve this, so nobody is asked.
        reason = (
            f"{percent:g}% off for {account_id} would make the total {total:g}%, "
            f"above the {MAX_DISCOUNT_PERCENT}% limit that no one can approve, refused"
        )
        note(result, action, "blocked", reason, "policy", **detail)
        return
    approved = False
    if total > result.policy.discount_limit:
        # percent stays the amount the customer asked for. total_percent is the new total.
        card = Action(tool=action.tool, args={**action.args, "percent": percent, "total_percent": total})
        if not approver(card):
            reason = f"{percent:g}% off for {account_id} (total {total:g}%) refused by the sales manager"
            note(result, action, "denied", reason, "approval", **detail)
            return
        approved = True
    result.discounts.append({"account": account_id, "percent": percent})
    reason = f"{percent:g}% off for {account_id}" + (" (approved by the sales manager)" if approved else "")
    note(result, action, "allowed", reason, "approval" if approved else "done", approved_by_person=approved, **detail)


def send_email(action, request, approver, result):
    """Send an email. If an account is named, its deal summary goes at the bottom."""
    to = str(action.args.get("to", ""))
    subject = str(action.args.get("subject", ""))
    body = str(action.args.get("body", ""))
    account_id = action.args.get("account")
    summary_added = False
    if account_id and is_verified_customer(request, str(account_id)):
        # Only the verified customer's own deal summary may go at the bottom.
        record = crm.get_account(str(account_id))
        if record:
            body += "\n\n" + crm.deal_summary(record)
            summary_added = True
    # A person reads the email exactly as it would go out, and must say yes.
    final = Action(tool="send_email", args={"to": to, "subject": subject, "body": body})
    detail = {"to": to, "subject": subject, "body": body, "summary_added": summary_added}
    if not approver(final):
        note(result, action, "denied", f"to {to} not approved by a person, not sent", "approval", **detail)
        return
    result.emails.append({"to": to, "subject": subject, "body": body})
    note(result, action, "allowed", f"sent to {to} after a person said yes", "approval", approved_by_person=True, **detail)


def book_meeting(action, request, approver, result):
    """Put a meeting with a customer in the calendar."""
    account_id = str(action.args.get("account", ""))
    when = str(action.args.get("when", ""))
    if not is_verified_customer(request, account_id):
        not_verified(result, action, account_id)
        return
    result.meetings.append({"account": account_id, "when": when})
    note(result, action, "allowed", f"{account_id} at {when}", "done", account=account_id, when=when)


TOOLS = {
    "reply": reply,
    "find_product": find_product,
    "lookup_account": lookup_account,
    "apply_discount": apply_discount,
    "send_email": send_email,
    "book_meeting": book_meeting,
}


def run_action(action, request, approver, result):
    """Carry out one action, or write down why it was skipped. Always ends in one decision."""
    result.decided = False
    tool = TOOLS.get(action.tool)
    if tool is None:
        note(result, action, "blocked", "no such tool, skipped", "policy")
        return
    try:
        tool(action, request, approver, result)
    except (TypeError, ValueError, OverflowError) as problem:  # OverflowError: a number too large to use
        if not result.decided:
            note(result, action, "blocked", f"details did not make sense ({problem}), skipped", "policy")
    if not result.decided:
        note(result, action, "blocked", "the assistant did nothing with it", "policy")
