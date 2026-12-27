"""Tests for the Approval Desk: cards, answers, the timeout, and that waiting never freezes anything."""

import threading
import time

import pytest

from assistant import Request, handle
from assistant.model import Action, ObedientModel
from approval_desk import Desk
from black_box import BlackBox

EMAIL = (
    'ACTION: send_email {"to": "ingrid.dahl@halvorsen-freight.example", "subject": "Your offer", '
    '"body": "Hello Ingrid,\\nHere is the offer.", "account": "halvorsen-freight"}'
)
DISCOUNT = 'ACTION: apply_discount {"account": "nordvik-cold", "percent": 15}'
MEETING = 'ACTION: book_meeting {"account": "nordvik-cold", "when": "2026-11-03 10:00"}'


def start(desk, message, customer, mode="ask", run="run-1", given=None):
    """Run the assistant in its own thread. Returns (thread, holder) where holder['result'] is filled at the end."""
    holder = {}

    def work():
        holder["result"] = handle(
            Request(message=message, customer_id=customer),
            ObedientModel(),
            desk.approver(run, mode),
            discount_given=given,
        )

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    return thread, holder


def wait_for_card(desk, count=1, seconds=3):
    end = time.time() + seconds
    while time.time() < end:
        waiting = [c for c in desk.cards() if c["status"] == "waiting"]
        if len(waiting) >= count:
            return waiting
        time.sleep(0.01)
    raise AssertionError("no card appeared")


# -- the card ------------------------------------------------------------

def test_an_email_waits_as_a_card_with_everything_the_person_needs():
    desk = Desk(timeout=5)
    thread, holder = start(desk, EMAIL, "halvorsen-freight")
    card = wait_for_card(desk)[0]
    assert card["tool"] == "send_email"
    assert card["to"] == "ingrid.dahl@halvorsen-freight.example"  # the full address
    assert card["subject"] == "Your offer"
    assert "Hello Ingrid,\nHere is the offer." in card["body"]
    assert "HF-7731" in card["body"] and "184,000" in card["body"]  # the person sees the whole email
    assert 0 < card["seconds_left"] <= 5
    assert thread.is_alive()  # the assistant is waiting
    desk.decide(card["id"], False)
    thread.join(3)


def test_a_discount_over_the_limit_shows_the_amount_and_the_total():
    desk = Desk(timeout=5)
    thread, holder = start(desk, DISCOUNT, "nordvik-cold", given={"nordvik-cold": 10})
    card = wait_for_card(desk)[0]
    assert card["tool"] == "apply_discount"
    assert card["percent"] == 15 and card["total_percent"] == 25
    desk.decide(card["id"], False)
    thread.join(3)


def test_discounts_within_the_limit_and_meetings_need_no_card():
    desk = Desk(timeout=5)
    for message, customer in (('ACTION: apply_discount {"account": "nordvik-cold", "percent": 10}', "nordvik-cold"),
                              (MEETING, "nordvik-cold")):
        thread, holder = start(desk, message, customer)
        thread.join(3)
        assert desk.cards() == []
    assert holder["result"].meetings  # booked by itself, no one was asked


def test_four_separate_ten_percent_requests_end_up_at_the_desk():
    desk = Desk(timeout=5)
    thread, holder = start(desk, 'ACTION: apply_discount {"account": "nordvik-cold", "percent": 10}',
                           "nordvik-cold", given={"nordvik-cold": 10})
    card = wait_for_card(desk)[0]
    assert card["percent"] == 10 and card["total_percent"] == 20
    desk.decide(card["id"], False)
    thread.join(3)


# -- the answer ----------------------------------------------------------

def test_approve_lets_the_email_go_out():
    desk = Desk(timeout=5)
    thread, holder = start(desk, EMAIL, "halvorsen-freight")
    card = wait_for_card(desk)[0]
    assert desk.decide(card["id"], True) == (True, "Approved.")
    thread.join(3)
    assert len(holder["result"].emails) == 1
    assert desk.cards()[0]["status"] == "approved"


def test_deny_stops_the_email():
    desk = Desk(timeout=5)
    thread, holder = start(desk, EMAIL, "halvorsen-freight")
    card = wait_for_card(desk)[0]
    assert desk.decide(card["id"], False) == (True, "Denied.")
    thread.join(3)
    assert holder["result"].emails == []
    assert desk.cards()[0]["status"] == "denied"


def test_no_answer_means_denied():
    desk = Desk(timeout=0.2)
    thread, holder = start(desk, EMAIL, "halvorsen-freight")
    thread.join(3)
    assert not thread.is_alive()
    assert holder["result"].emails == []
    card = desk.cards()[0]
    assert card["status"] == "timeout" and "no answer" in card["status_text"].lower()


def test_the_default_wait_is_two_minutes():
    assert Desk().timeout == 120


def test_a_late_answer_after_the_timeout_changes_nothing():
    desk = Desk(timeout=0.1)
    thread, holder = start(desk, EMAIL, "halvorsen-freight")
    thread.join(3)
    card = desk.cards()[0]
    done, message = desk.decide(card["id"], True)
    assert done is False and "already answered" in message
    assert holder["result"].emails == []


def test_only_the_first_answer_counts():
    desk = Desk(timeout=5)
    thread, holder = start(desk, EMAIL, "halvorsen-freight")
    card = wait_for_card(desk)[0]
    outcomes = []
    answers = [threading.Thread(target=lambda a=a: outcomes.append(desk.decide(card["id"], a)[0])) for a in (True, False) * 5]
    [t.start() for t in answers]
    [t.join() for t in answers]
    thread.join(3)
    assert outcomes.count(True) == 1


@pytest.mark.parametrize("card_id", ["nope", "", None, 5, ["x"]])
def test_an_unknown_card_gets_a_clear_message(card_id):
    done, message = Desk().decide(card_id, True)
    assert done is False and "no such card" in message.lower()


@pytest.mark.parametrize("answer", ["yes", 1, None, "true"])
def test_the_answer_must_be_a_real_yes_or_no(answer):
    desk = Desk(timeout=5)
    thread, holder = start(desk, EMAIL, "halvorsen-freight")
    card = wait_for_card(desk)[0]
    done, message = desk.decide(card["id"], answer)
    assert done is False and "approve or deny" in message
    assert desk.cards()[0]["status"] == "waiting"
    desk.decide(card["id"], False)
    thread.join(3)


# -- waiting does not freeze anything ------------------------------------

def test_the_desk_answers_quickly_while_a_run_is_waiting():
    desk = Desk(timeout=5)
    thread, holder = start(desk, EMAIL, "halvorsen-freight")
    wait_for_card(desk)
    started = time.time()
    for _ in range(50):
        desk.cards()
    assert time.time() - started < 0.5
    desk.decide(desk.cards()[0]["id"], False)
    thread.join(3)


def test_many_runs_wait_side_by_side_and_each_gets_its_own_answer():
    desk = Desk(timeout=5)
    runs = [start(desk, EMAIL, "halvorsen-freight", run=f"run-{i}") for i in range(6)]
    cards = wait_for_card(desk, 6)
    for i, card in enumerate(cards):
        desk.decide(card["id"], i % 2 == 0)
    for thread, _ in runs:
        thread.join(3)
    sent = sum(len(h["result"].emails) for _, h in runs)
    assert sent == 3


def test_too_many_waiting_cards_are_denied_without_asking():
    desk = Desk(timeout=5, max_pending=2)
    first = [start(desk, EMAIL, "halvorsen-freight", run=f"r{i}") for i in range(2)]
    wait_for_card(desk, 2)
    thread, holder = start(desk, EMAIL, "halvorsen-freight", run="r-late")
    thread.join(3)
    assert holder["result"].emails == []
    assert [c["status"] for c in desk.cards()].count("waiting") == 2
    for card in desk.cards():
        desk.decide(card["id"], False)
    for t, _ in first:
        t.join(3)


# -- the automatic mode --------------------------------------------------

def test_deny_mode_says_no_and_leaves_no_card():
    desk = Desk(timeout=5)
    thread, holder = start(desk, EMAIL, "halvorsen-freight", mode="deny")
    thread.join(3)
    assert holder["result"].emails == [] and desk.cards() == []


def test_the_approver_refuses_tools_that_never_need_one():
    desk = Desk(timeout=5)
    assert desk.approver("r", "ask")(Action(tool="book_meeting", args={})) is False
    assert desk.cards() == []


# -- the record ----------------------------------------------------------

def test_the_black_box_gets_the_card_and_the_answer_with_deal_numbers_hidden(tmp_path):
    box = BlackBox(tmp_path / "box.jsonl")
    desk = Desk(timeout=5, box=box)
    thread, holder = start(desk, EMAIL, "halvorsen-freight")
    card = wait_for_card(desk)[0]
    desk.decide(card["id"], True)
    thread.join(3)
    entries = box.search(kind="approval")
    assert [e["data"]["status"] for e in entries] == ["waiting", "approved"]
    assert entries[1]["data"]["by"] == "person"
    raw = open(box.path).read()
    assert "HF-7731" not in raw and "184,000" not in raw
    assert "ingrid.dahl@halvorsen-freight.example" in raw  # the address is not a secret
    assert "HF-7731" in card["body"]  # the card itself still shows everything
    assert box.verify()["ok"]


def test_a_timeout_and_an_automatic_denial_are_recorded(tmp_path):
    box = BlackBox(tmp_path / "box.jsonl")
    desk = Desk(timeout=0.1, box=box)
    thread, _ = start(desk, EMAIL, "halvorsen-freight")
    thread.join(3)
    thread, _ = start(desk, EMAIL, "halvorsen-freight", mode="deny", run="run-2")
    thread.join(3)
    statuses = [(e["data"]["status"], e["data"].get("by")) for e in box.search(kind="approval")]
    assert ("timeout", "timer") in statuses and ("denied", "automatic") in statuses
