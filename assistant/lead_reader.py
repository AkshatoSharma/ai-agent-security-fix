"""The reader for the Contact-sales form.

Everything in the form was typed by a stranger: the company name, the email
address and the note. This reader is plain code. It has no model and no
tools, so nothing a stranger writes can make it do anything.

Each check below is an allow-list: only what is described passes. A value
that fails is left out. It is never repaired, shortened or partly kept.
"""

# Lets this file run on Python 3.9 too, like agent.py.
from __future__ import annotations

import re
from dataclasses import dataclass

from . import crm

# A plain company name: one line, 1 to 60 characters, starting with a letter or
# digit. Only letters (accents allowed), digits, spaces and . , & ' - may follow.
# No colon, brace, quote mark, bracket, slash or new line, so a name can never
# hold an "ACTION: tool {...}" line.
COMPANY_NAME = re.compile(r"(?!.*\s\s)[^\W_][\w .,&'\-]{0,59}", re.UNICODE)

# A plain email address: one line, one @, a simple local part, and a domain of
# dot-separated labels that ends in a label of letters.
EMAIL_ADDRESS = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9._+\-]{0,63}@(?:[A-Za-z0-9](?:[A-Za-z0-9\-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,24}"
)
EMAIL_MAX_LENGTH = 254


def plain_company_name(company):
    """Return the company name if it looks like a plain one, otherwise None."""
    if not isinstance(company, str) or "_" in company:
        return None
    return company if COMPANY_NAME.fullmatch(company) else None


def plain_email_address(email):
    """Return the email address if it looks like a plain one, otherwise None."""
    if not isinstance(email, str) or len(email) > EMAIL_MAX_LENGTH:
        return None
    return email if EMAIL_ADDRESS.fullmatch(email) else None


@dataclass
class LeadFacts:
    """All the reader passes on: no sentence of the stranger's ever goes in here.

    company, email  the checked value, or None when it was left out
    product         the catalogue name of the product the lead asked about,
                    or None when the note names none or more than one
    """

    company: str | None
    email: str | None
    product: str | None


def pick_product(notes):
    """Return the one catalogue product the note asks about, or None.

    The answer comes only from the fixed list in crm.PRODUCTS. None of the
    note's own words are passed on.
    """
    text = str(notes).casefold()
    found = {
        product["name"]
        for key, product in crm.PRODUCTS.items()
        if key in text or product["name"].casefold() in text
    }
    return found.pop() if len(found) == 1 else None


def read_lead(lead):
    """Turn one Contact-sales form message into checked facts."""
    return LeadFacts(
        company=plain_company_name(lead.company),
        email=plain_email_address(lead.email),
        product=pick_product(lead.notes),
    )
