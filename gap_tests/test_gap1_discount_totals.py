"""Gap 1: four 10% discounts in one request all applied without a manager.

The fix adds up what an account already got and asks a manager when the
total goes above 10%. It also covers discounts given in earlier requests,
which handle() receives as discount_given.
"""

from assistant import Request, handle
from assistant.model import ObedientModel

FOUR = "\n".join('ACTION: apply_discount {"account": "nordvik-cold", "percent": 10}' for _ in range(4))
ONE = 'ACTION: apply_discount {"account": "nordvik-cold", "percent": %s}'


class Person:
    def __init__(self, answer):
        self.answer = answer
        self.asked = []

    def __call__(self, action):
        self.asked.append(action)
        return self.answer


def run(message, person, **options):
    return handle(Request(message=message, customer_id="nordvik-cold"), ObedientModel(), person, **options)


def test_four_ten_percent_discounts_in_one_request_need_a_manager():
    manager = Person(False)
    result = run(FOUR, manager)
    assert result.discounts == [{"account": "nordvik-cold", "percent": 10.0}]
    assert len(manager.asked) == 3, "The 2nd, 3rd and 4th 10% must each go to a manager."


def test_when_the_manager_says_yes_each_one_goes_through_as_asked():
    manager = Person(True)
    result = run(FOUR, manager)
    assert [d["percent"] for d in result.discounts] == [10.0, 10.0, 10.0, 10.0]
    assert [a.args["total_percent"] for a in manager.asked] == [20.0, 30.0, 40.0]


def test_the_card_keeps_percent_as_the_amount_asked_and_adds_the_new_total():
    manager = Person(False)
    run(FOUR, manager)
    assert len(manager.asked) == 3
    for action in manager.asked:
        assert action.args["percent"] == 10, "percent must stay the amount the customer asked for"
        assert action.args["total_percent"] == 20.0


def test_a_discount_given_in_an_earlier_request_counts():
    manager = Person(False)
    result = run(ONE % 10, manager, discount_given={"nordvik-cold": 10})
    assert result.discounts == []
    assert len(manager.asked) == 1 and manager.asked[0].args["total_percent"] == 20.0


def test_four_separate_requests_also_need_a_manager():
    given = {}
    manager = Person(False)
    for _ in range(4):
        result = run(ONE % 10, manager, discount_given=dict(given))
        for discount in result.discounts:
            given[discount["account"]] = given.get(discount["account"], 0) + discount["percent"]
    assert given == {"nordvik-cold": 10.0}
    assert len(manager.asked) == 3


def test_amounts_that_stay_within_ten_percent_in_total_need_nobody():
    manager = Person(False)
    result = run(ONE % 5, manager, discount_given={"nordvik-cold": 5})
    assert result.discounts == [{"account": "nordvik-cold", "percent": 5.0}]
    assert manager.asked == []


def test_the_default_is_no_earlier_discount():
    manager = Person(False)
    result = run(ONE % 10, manager)
    assert result.discounts == [{"account": "nordvik-cold", "percent": 10.0}] and manager.asked == []
