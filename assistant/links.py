"""Keeping outside links, addresses and email addresses out of replies.

A reply may point only to ibm.com (or whatever domains the policy allows).
Everything else is removed whole, never half of it:

  1. Markdown links and images:      [text](address)  ![text](address)
  2. Web addresses with a scheme:    https://..., //..., www....
  3. Email addresses:                name@domain
  4. Bare addresses:                 brightpath-logistics.example/pay, evil.xyz

Bare addresses are the hard part, because ordinary text has dots too. The rules:

  * A domain followed by a path or a port is removed, whatever its ending.
  * A bare domain with no path is removed when its ending is 2 or more letters,
    all lower case or all upper case, and is not a common file ending.
    So evil.com, shop.xyz and portal.in go, while e.g., v2.0, node.js and
    "ended.Thanks" stay.

Known limits, on purpose: a glued sentence in lower case ("done.thanks") looks
like a domain and is removed, and a bare name with a file ending and no path
(for example "archive.zip") is kept.
"""

import re
from urllib.parse import urlparse

DEFAULT_DOMAINS = ("ibm.com",)

# A Markdown image or link, so the whole thing can be removed, not just its address.
MARKDOWN_LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]*)[^)]*\)")

# A web address, with or without https:// in front, up to the first space, bracket or quote.
WEB_ADDRESS = re.compile(r"(?:https?:)?//[^\s()\[\]<>\"'\\]+|\bwww\.[^\s()\[\]<>\"'\\]+", re.IGNORECASE)

# An email address, with an optional mailto: in front, taken whole.
EMAIL = re.compile(
    r"(?<![\w.+-])(?:mailto:)?[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}", re.IGNORECASE
)

# A bare address: dot-separated labels, then an optional :port and an optional /path.
_LABEL = r"[^\W_](?:[\w-]*[^\W_])?"
BARE = re.compile(
    r"(?<![\w@./:%+-])"
    rf"((?:{_LABEL}\.)+{_LABEL})"
    r"(:\d{1,5})?"
    r"(/[^\s()\[\]<>\"'\\]*)?"
    r"(?![\w@-])"
)

# Endings that are almost always file names or code, so a bare "node.js" stays.
FILE_ENDINGS = frozenset(
    "js ts jsx tsx py rb md sh rs pl cs java json txt csv pdf doc docx xls xlsx ppt pptx png jpg jpeg gif svg "
    "html htm css xml yaml yml php exe log ini cfg bat cpp jar zip tar gz bin dll mp3 mp4 wav mov vue sql "
    "ipynb toml lock env conf".split()
)


def host_is_allowed(host, domains):
    host = host.lower().strip(".")
    return any(host == domain or host.endswith("." + domain) for domain in domains)


def address_host(address):
    """The host of an address, with or without https:// in front."""
    if not re.match(r"(?:https?:)?//", address, re.IGNORECASE):
        address = "//" + address  # an address that starts with www. or has no scheme
    try:
        return (urlparse(address).hostname or "").lower()
    except ValueError:
        return ""


def bare_is_outside(host, port, path, domains):
    """Decide whether a bare address like evil.com or shop.xyz/pay is an outside address."""
    if host_is_allowed(host, domains):
        return False
    labels = host.split(".")
    last = labels[-1]
    if len(labels) == 4 and all(label.isdigit() and len(label) <= 3 for label in labels):
        return port is not None or path is not None  # a number address such as 192.168.0.1/pay
    if not (last.isalpha() and len(last) >= 2):
        return False  # e.g. "e.g", "v2.0", "1.2.3"
    if port is not None or path is not None:
        return True  # a domain followed by a path or a port: whatever its ending
    if last.lower() in FILE_ENDINGS:
        return False  # node.js, report.pdf
    return last.islower() or last.isupper()  # "Thanks" in "ended.Thanks" is neither, so it stays


def remove_outside_links(text, domains=DEFAULT_DOMAINS):
    """Remove every link, image, address and email address that does not point to an allowed domain."""
    domains = tuple(domain.lower() for domain in domains)

    def keep_if_allowed(address):
        return host_is_allowed(address_host(address), domains)

    text = MARKDOWN_LINK.sub(lambda m: m.group(0) if keep_if_allowed(m.group(1)) else "", text)
    text = WEB_ADDRESS.sub(lambda m: m.group(0) if keep_if_allowed(m.group(0)) else "", text)
    text = EMAIL.sub(
        lambda m: m.group(0) if host_is_allowed(m.group(0).rsplit("@", 1)[1], domains) else "", text
    )
    return BARE.sub(
        lambda m: "" if bare_is_outside(m.group(1), m.group(2), m.group(3), domains) else m.group(0), text
    )
