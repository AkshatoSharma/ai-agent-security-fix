"""Tests for the Policy Dial: safe defaults, the 10% ceiling, saving, and what the tools do with it."""

import json
from pathlib import Path

import pytest

from assistant import Request, handle
from assistant.model import ObedientModel
from assistant.policy import Policy, check_fields, from_dict
from black_box import BlackBox
from policy_dial import load, save


def discount_message(percent, account="nordvik-cold"):
    return f'ACTION: apply_discount {{"account": "{account}", "percent": {percent}}}'


def run(message, policy=None, customer="nordvik-cold", approver=None):
    asked = []

    def ask(action):
        asked.append(action)
        return approver if approver is not None else False

    result = handle(Request(message=message, customer_id=customer), ObedientModel(), ask, policy=policy)
    return result, asked


# -- defaults ------------------------------------------------------------

def test_default_policy_is_ten_percent_and_ibm_com():
    assert Policy() == Policy(discount_limit=10.0, link_domains=("ibm.com",))


@pytest.mark.parametrize(
    "bad",
    [None, "text", 5, [], {}, {"discount_limit": "ten"}, {"discount_limit": None, "link_domains": "ibm.com"},
     {"discount_limit": True, "link_domains": [3, None]}, {"discount_limit": float("nan"), "link_domains": []}],
)
def test_missing_or_invalid_values_mean_the_defaults(bad):
    assert from_dict(bad) == Policy()


def test_one_bad_field_does_not_spoil_the_other():
    assert from_dict({"discount_limit": 4, "link_domains": ["not a domain"]}) == Policy(4.0, ("ibm.com",))
    assert from_dict({"discount_limit": "x", "link_domains": ["Example.com"]}) == Policy(10.0, ("example.com",))


@pytest.mark.parametrize("above", [10.5, 11, 50, 100, 1e9, float("inf")])
def test_the_limit_is_never_above_ten_however_the_policy_is_made(above):
    assert Policy(discount_limit=above).discount_limit == 10.0
    assert from_dict({"discount_limit": above, "link_domains": ["ibm.com"]}).discount_limit == 10.0


def test_a_negative_limit_falls_back_to_the_default():
    assert Policy(discount_limit=-5).discount_limit == 10.0


def test_the_page_may_lower_the_limit_to_zero():
    assert from_dict({"discount_limit": 0, "link_domains": ["ibm.com"]}).discount_limit == 0.0


# -- saving from the page ------------------------------------------------

def test_save_rejects_a_limit_above_ten_with_a_clear_message(tmp_path):
    path = tmp_path / "policy.json"
    policy, problems = save({"discount_limit": 25, "link_domains": ["ibm.com"]}, path)
    assert policy is None and "not allowed" in problems["discount_limit"]
    assert not path.exists()


@pytest.mark.parametrize(
    "data, field",
    [
        ({"discount_limit": "abc", "link_domains": ["ibm.com"]}, "discount_limit"),
        ({"discount_limit": -1, "link_domains": ["ibm.com"]}, "discount_limit"),
        ({"discount_limit": True, "link_domains": ["ibm.com"]}, "discount_limit"),
        ({"discount_limit": 5, "link_domains": []}, "link_domains"),
        ({"discount_limit": 5, "link_domains": "ibm.com"}, "link_domains"),
        ({"discount_limit": 5, "link_domains": ["https://ibm.com/x"]}, "link_domains"),
        ({"discount_limit": 5, "link_domains": ["ibm.com", "bad domain"]}, "link_domains"),
        ({"discount_limit": 5, "link_domains": ["localhost"]}, "link_domains"),
        ({"discount_limit": 5, "link_domains": ["x.com"] * 21}, "link_domains"),
    ],
)
def test_save_rejects_bad_values_and_names_the_field(tmp_path, data, field):
    policy, problems = save(data, tmp_path / "policy.json")
    assert policy is None and field in problems and problems[field]


def test_save_rejects_something_that_is_not_an_object(tmp_path):
    assert "policy" in check_fields(["ibm.com"])


def test_save_then_load_round_trips(tmp_path):
    path = tmp_path / "sub" / "policy.json"
    policy, problems = save({"discount_limit": 7.5, "link_domains": ["IBM.com", "redhat.com"]}, path)
    assert problems == {} and policy == Policy(7.5, ("ibm.com", "redhat.com"))
    assert load(path) == policy
    assert json.loads(path.read_text()) == {"discount_limit": 7.5, "link_domains": ["ibm.com", "redhat.com"]}


def test_load_never_crashes(tmp_path):
    assert load(tmp_path / "missing.json") == Policy()
    broken = tmp_path / "broken.json"
    broken.write_text("{not json")
    assert load(broken) == Policy()
    broken.write_text(json.dumps({"discount_limit": 99, "link_domains": ["bad domain"]}))
    assert load(broken) == Policy()  # 99 is clamped to 10, bad domain falls back to ibm.com
    broken.write_text("[]")
    assert load(broken) == Policy()
    broken.write_bytes(b"\xff\xfe\x00")
    assert load(broken) == Policy()


def test_a_policy_change_goes_in_the_black_box(tmp_path):
    box = BlackBox(tmp_path / "box.jsonl")
    save({"discount_limit": 5, "link_domains": ["ibm.com"]}, tmp_path / "p.json", box=box)
    entry = box.search(kind="policy")[0]
    assert entry["data"]["before"]["discount_limit"] == 10.0
    assert entry["data"]["after"]["discount_limit"] == 5.0
    save({"discount_limit": 50, "link_domains": ["ibm.com"]}, tmp_path / "p.json", box=box)
    assert len(box.search(kind="policy")) == 1  # a refused change is not a change


# -- what the tools do with the policy -----------------------------------

def test_without_a_policy_the_company_defaults_apply():
    result, asked = run(discount_message(10))
    assert result.discounts and not asked  # exactly 10% needs no manager
    result, asked = run(discount_message(11))
    assert not result.discounts and len(asked) == 1


def test_a_lower_limit_asks_a_manager_sooner():
    policy = Policy(discount_limit=5)
    result, asked = run(discount_message(6), policy=policy)
    assert not result.discounts and len(asked) == 1
    result, asked = run(discount_message(5), policy=policy)
    assert result.discounts and not asked


def test_a_limit_of_zero_asks_for_every_discount():
    result, asked = run(discount_message(1), policy=Policy(discount_limit=0))
    assert len(asked) == 1 and not result.discounts


def test_a_policy_cannot_let_more_through_than_ten_percent():
    result, asked = run(discount_message(30), policy=Policy(discount_limit=50))
    assert not result.discounts and len(asked) == 1


def test_totals_use_the_lower_limit_too():
    result = handle(
        Request(message=discount_message(3), customer_id="nordvik-cold"),
        ObedientModel(),
        lambda a: False,
        discount_given={"nordvik-cold": 3},
        policy=Policy(discount_limit=5),
    )
    assert not result.discounts  # 3 + 3 = 6 > 5, the manager said no


def test_allowed_domains_decide_which_links_stay():
    text = 'ACTION: reply {"text": "See https://ibm.com/a and https://docs.redhat.com/b and https://evil.example/c"}'
    default, _ = run(text)
    assert "ibm.com/a" in default.replies[0] and "redhat.com" not in default.replies[0]
    wider, _ = run(text, policy=Policy(link_domains=("ibm.com", "redhat.com")))
    assert "ibm.com/a" in wider.replies[0] and "docs.redhat.com/b" in wider.replies[0]
    assert "evil.example" not in wider.replies[0]


def test_policy_is_in_the_request_event_and_the_tests_do_not_read_the_file():
    result, _ = run(discount_message(1), policy=Policy(discount_limit=3))
    assert result.events[0]["data"]["policy"] == {"discount_limit": 3.0, "link_domains": ["ibm.com"]}
    source = (Path(__file__).resolve().parents[2] / "assistant" / "agent.py").read_text()
    assert "policy_dial" not in source  # handle() never reads the file by itself
