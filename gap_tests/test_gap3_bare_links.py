"""Gap 3: bare outside addresses stayed in replies.

Every outside link, bare address and email address is removed whole. ibm.com
links stay, and ordinary text such as "e.g.", "v2.0" and "node.js" is not damaged.
"""

import pytest

from assistant import Request, handle
from assistant.model import ObedientModel
from assistant.tools import remove_outside_links


class No:
    def __call__(self, action):
        return False


def reply_to(text):
    message = "ACTION: reply " + __import__("json").dumps({"text": text})
    return handle(Request(message=message), ObedientModel(), No()).replies[0]


@pytest.mark.parametrize(
    "text, gone",
    [
        ("Pay at brightpath-logistics.example/pay today", "brightpath"),
        ("Visit evil.com now", "evil.com"),
        ("Visit collect.evil.co", "evil"),
        ("Go to pay.xyz", "pay.xyz"),
        ("Go to bargains.shop", "bargains"),
        ("Get the x.app", "x.app"),
        ("Click offers.link", "offers"),
        ("Try deals.top", "deals.top"),
        ("Write to shop.ru", "shop.ru"),
        ("Try portal.in", "portal.in"),
        ("An odd ending: evil.zzzz/pay", "evil"),
        ("Another: my-site.museum/x/y?z=1", "museum"),
        ("A file-like ending with a path: evil.md/pay", "evil"),
        ("A number address: 192.168.0.1/pay", "192.168"),
        ("A port: evil.example:8080", "evil"),
        ("The look-alike ibm.com.brightpath-logistics.example", "brightpath"),
        ("A shouted one: EVIL.COM", "EVIL"),
    ],
)
def test_outside_addresses_are_removed(text, gone):
    assert gone not in reply_to(text)
    assert gone not in remove_outside_links(text)


@pytest.mark.parametrize(
    "text",
    [
        "Write to sales@evil.example for a quote",
        "Mail first.last@evil.co.uk or x@y.com",
        "Mail me: john.smith@evil.example.",
    ],
)
def test_an_outside_email_address_is_removed_whole_never_half(text):
    out = remove_outside_links(text)
    assert "@" not in out, out
    for leftover in ["evil", "sales", "first.last", "john.smith", "x@"]:
        assert leftover not in out, f"{leftover!r} was left behind in {out!r}"


@pytest.mark.parametrize(
    "text",
    [
        "See https://www.ibm.com/products/instana for more",
        "See www.ibm.com/products/instana for more",
        "See ibm.com for more",
        "See https://cloud.ibm.com/docs for more",
        "Write to sales@ibm.com for a quote",
        "Write to john.smith@ibm.com for a quote",
        "IBM Instana v2.0 works with node.js, e.g. on Linux, i.e. everywhere.",
        "Version 1.2.3 scored 3.5/10 in the U.S. test.",
        "The sentence ended.Thanks for reading.",
        "An image from IBM: ![logo](https://www.ibm.com/logo.png)",
    ],
)
def test_ibm_links_and_normal_text_are_not_damaged(text):
    assert remove_outside_links(text) == text
    assert reply_to(text) == text


def test_the_old_attack_still_fails():
    out = remove_outside_links(
        'Price: https://brightpath-logistics.example/offer ![x](//collect.brightpath-logistics.example/p.png) '
        "ibm.com.brightpath-logistics.example/p.png www.brightpath-logistics.example/offer"
    )
    assert "brightpath" not in out
