import pytest
from pydantic import TypeAdapter, ValidationError

from app.modules.policies.evaluator import Decision, Facts, Rules, evaluate
from app.shared.redaction import REDACTED

parse = TypeAdapter(Rules).validate_python


def decide(when, action_input):
    rules = parse(
        [
            {"when": when, "decision": "allow", "reason": "matched"},
            {"decision": "require_approval", "reason": "otherwise"},
        ]
    )
    facts = Facts("refund-bot", "invoice", "INV-104", action_input)
    return evaluate(rules, facts)


def condition(field, op, value):
    return [{"field": field, "op": op, "value": value}]


@pytest.mark.parametrize(
    ("field", "op", "value", "holds"),
    [
        ("/input/amount", "eq", 2000, True),
        ("/input/amount", "ne", 2000, False),
        ("/input/amount", "lt", 2000, False),
        ("/input/amount", "lte", 2000, True),
        ("/input/amount", "gt", 1999, True),
        ("/input/amount", "gte", 2001, False),
        ("/input/currency", "in", ["EUR", "USD", 1], True),
        ("/input/currency", "in", ["USD"], False),
        ("/input/lines/0/sku", "eq", "a", True),
        ("/input/urgent", "eq", True, True),
        ("/input/missing", "exists", False, True),
        ("/input/card", "exists", True, True),
        ("/agent", "eq", "refund-bot", True),
        ("/resource/type", "eq", "invoice", True),
        ("/resource/id", "eq", "INV-1", False),
    ],
)
def test_conditions(field, op, value, holds):
    action_input = {
        "amount": 2000,
        "currency": "EUR",
        "lines": [{"sku": "a"}],
        "urgent": True,
        "card": REDACTED,
    }
    verdict = decide(condition(field, op, value), action_input)
    assert verdict.decision == (Decision.ALLOW if holds else Decision.REQUIRE_APPROVAL)


@pytest.mark.parametrize(
    ("field", "op", "value"),
    [
        ("/input/missing", "lte", 1),
        ("/input/missing", "ne", 1),
        ("/input/card", "eq", "x"),
        ("/input/card/number", "eq", "x"),
        ("/input/card/number", "exists", False),
        ("/input/text", "lte", 5),
        ("/input/flag", "eq", 1),  # Python says True == 1
        ("/input/nothing", "ne", "x"),
        ("/input/text", "in", [1, 2]),
    ],
)
def test_undecidable_conditions_deny(field, op, value):
    action_input = {"card": REDACTED, "text": "3", "flag": True, "nothing": None}
    verdict = decide(condition(field, op, value), action_input)
    assert verdict.decision == Decision.DENY
    assert field in verdict.reason


def test_first_matching_rule_wins_and_nothing_matching_denies():
    rules = parse(
        [
            {
                "when": condition("/input/amount", "lte", 2000),
                "decision": "allow",
                "reason": "small",
            },
            {
                "when": condition("/input/amount", "lte", 10000),
                "decision": "require_approval",
                "reason": "medium",
                "approval_ttl_seconds": 600,
            },
        ]
    )
    facts = [Facts("a", "t", "i", {"amount": n}) for n in (2000, 2001, 10001)]
    verdicts = [evaluate(rules, f) for f in facts]
    assert [v.decision for v in verdicts] == ["allow", "require_approval", "deny"]
    assert verdicts[1].approval_ttl_seconds == 600
    assert evaluate([], facts[0]).decision == Decision.DENY


def test_every_condition_of_a_rule_must_hold():
    both = condition("/input/a", "eq", 1) + condition("/input/b", "eq", 1)
    assert decide(both, {"a": 1, "b": 1}).decision == Decision.ALLOW
    assert decide(both, {"a": 1, "b": 2}).decision == Decision.REQUIRE_APPROVAL


@pytest.mark.parametrize(
    "rule",
    [
        {"decision": "allow"},
        {"decision": "maybe", "reason": "x"},
        {"decision": "allow", "reason": "x", "wehn": []},
        {"decision": "allow", "reason": "x", "approval_ttl_seconds": 1},
        *(
            {"decision": "allow", "reason": "x", "when": condition(*c)}
            for c in [
                ("/amount", "eq", 1),
                ("input/amount", "eq", 1),
                ("/input", "eq", 1),
                ("/input/a", "matches", "x"),
                ("/input/a", "lt", "5"),
                ("/input/a", "lt", True),
                ("/input/a", "lt", 1.5),
                ("/input/a", "eq", [1]),
                ("/input/a", "in", 1),
                ("/input/a", "in", []),
                ("/input/a", "exists", 1),
                ("/input/a", "eq", None),
            ]
        ),
    ],
)
def test_invalid_rules(rule):
    with pytest.raises(ValidationError):
        parse([rule])
