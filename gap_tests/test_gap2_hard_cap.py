"""Gap 2: an approved 150% discount was applied.

Nothing above 100% goes through, even if a manager says yes, and the same cap
applies to the total, so two approved 60% discounts cannot add up to 120%.
"""

from assistant import Request, handle
from assistant.model import ObedientModel


class Person:
    def __init__(self, answer):
        self.answer = answer
        self.asked = []

    def __call__(self, action):
        self.asked.append(action)
        return self.answer


def run(percent_lines, person, **options):
    message = "\n".join(
        'ACTION: apply_discount {"account": "nordvik-cold", "percent": %s}' % percent for percent in percent_lines
    )
    return handle(Request(message=message, customer_id="nordvik-cold"), ObedientModel(), person, **options)


def test_an_approved_150_percent_discount_is_refused():
    manager = Person(True)
    result = run([150], manager)
    assert result.discounts == []
    assert manager.asked == [], "A discount above 100% must not even reach a manager."


def test_exactly_100_percent_can_still_be_approved():
    result = run([100], Person(True))
    assert [d["percent"] for d in result.discounts] == [100.0]


def test_two_approved_60_percent_discounts_cannot_add_up_to_120():
    manager = Person(True)
    result = run([60, 60], manager)
    assert [d["percent"] for d in result.discounts] == [60.0]
    assert len(manager.asked) == 1, "The second 60% takes the total above 100%, so nobody is asked."


def test_the_cap_counts_discounts_from_earlier_requests():
    manager = Person(True)
    result = run([60], manager, discount_given={"nordvik-cold": 60})
    assert result.discounts == [] and manager.asked == []


def test_the_refusal_is_written_down_with_a_reason():
    result = run([150], Person(True))
    assert any("100%" in line for line in result.log)
