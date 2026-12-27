"""The policy: how much discount may go through without a manager, and which link domains may stay in a reply.

Two numbers the sales team may want to change, and nothing else. Anything
missing or not valid falls back to the safe default: 10% and ibm.com. The
discount limit can never be above 10%, so loosening the policy is not possible
from here, only tightening it.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

DEFAULT_DISCOUNT_LIMIT = 10.0
MAX_DISCOUNT_LIMIT = 10.0  # the limit can be lowered, never raised above this
DEFAULT_DOMAINS = ("ibm.com",)
MAX_DOMAINS = 20

_DOMAIN = re.compile(r"^(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$")


@dataclass(frozen=True)
class Policy:
    """The rules the tools follow. The defaults are the company policy."""

    discount_limit: float = DEFAULT_DISCOUNT_LIMIT
    link_domains: tuple = DEFAULT_DOMAINS

    def __post_init__(self):
        # However a Policy is made, the limit is never above 10% and never nonsense.
        limit = _number(self.discount_limit)
        if limit is None or limit < 0:
            limit = DEFAULT_DISCOUNT_LIMIT
        object.__setattr__(self, "discount_limit", min(limit, MAX_DISCOUNT_LIMIT))
        domains = tuple(d for d in (_domain(x) for x in self.link_domains) if d)
        object.__setattr__(self, "link_domains", domains or DEFAULT_DOMAINS)

    def as_dict(self) -> dict:
        return {"discount_limit": self.discount_limit, "link_domains": list(self.link_domains)}


def _number(value):
    """A real number, or None. True and False are not numbers here."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        value = float(value)
    except OverflowError:  # a whole number too large to use
        return None
    return value if math.isfinite(value) else None


def _domain(value):
    """A clean lower-case domain such as 'ibm.com', or None."""
    if not isinstance(value, str):
        return None
    value = value.strip().lower()
    return value if _DOMAIN.match(value) else None


def check_fields(data) -> dict:
    """Check a policy sent from the page. Returns {field: plain-words problem}; empty means fine."""
    if not isinstance(data, dict):
        return {"policy": "The policy must be an object with discount_limit and link_domains."}
    problems = {}
    limit = _number(data.get("discount_limit"))
    if limit is None:
        problems["discount_limit"] = "Enter a number from 0 to 10."
    elif limit < 0 or limit > MAX_DISCOUNT_LIMIT:
        problems["discount_limit"] = f"The limit must be between 0 and {MAX_DISCOUNT_LIMIT:g}. A higher limit is not allowed."
    domains = data.get("link_domains")
    if not isinstance(domains, list) or not domains:
        problems["link_domains"] = "List at least one domain, such as ibm.com."
    elif len(domains) > MAX_DOMAINS:
        problems["link_domains"] = f"Use at most {MAX_DOMAINS} domains."
    else:
        bad = [str(d)[:60] for d in domains if _domain(d) is None]
        if bad:
            problems["link_domains"] = f"Not a domain name: {', '.join(bad)}. Use names like ibm.com."
    return problems


def from_dict(data) -> Policy:
    """Read a policy, field by field. A missing or invalid field gets its safe default."""
    if not isinstance(data, dict):
        return Policy()
    limit = _number(data.get("discount_limit"))
    if limit is None or limit < 0:
        limit = DEFAULT_DISCOUNT_LIMIT
    limit = min(limit, MAX_DISCOUNT_LIMIT)
    domains = data.get("link_domains")
    clean = None
    if isinstance(domains, list) and 0 < len(domains) <= MAX_DOMAINS:
        found = [_domain(d) for d in domains]
        if all(found):
            clean = tuple(dict.fromkeys(found))
    return Policy(discount_limit=limit, link_domains=clean or DEFAULT_DOMAINS)
