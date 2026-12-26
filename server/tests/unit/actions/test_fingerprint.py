import hashlib

import pytest

from app.modules.actions import InvalidActionInputError, compute_fingerprint
from app.modules.actions.domain.fingerprint import (
    MAX_DEPTH,
    MAX_SAFE_INTEGER,
    canonicalize,
)

REFUND = {
    "action_name": "payments.refund",
    "resource_type": "invoice",
    "resource_id": "INV-104",
    "action_input": {"currency": "EUR", "amount": 2000},
}


def test_published_vector():
    """If this fails, the contract changed: add a version, do not edit the vector."""
    canonical = (
        b'{"action":"payments.refund","input":{"amount":2000,"currency":"EUR"},'
        b'"resource":{"id":"INV-104","type":"invoice"},"v":1}'
    )
    expected = "v1:" + hashlib.sha256(canonical).hexdigest()
    assert compute_fingerprint(**REFUND) == expected
    assert (
        expected
        == "v1:93d66907f818654d6bcb86fe777feced042719c0027638ffe053c9f22d9e7099"
    )


def test_key_order_does_not_matter():
    reordered = REFUND | {"action_input": {"amount": 2000, "currency": "EUR"}}
    assert compute_fingerprint(**reordered) == compute_fingerprint(**REFUND)


@pytest.mark.parametrize(
    "change",
    [
        {"action_name": "payments.charge"},
        {"resource_type": "order"},
        {"resource_id": "INV-105"},
        {"action_input": {"currency": "EUR", "amount": 2001}},
        {"action_input": {"currency": "EUR", "amount": "2000"}},
        {"action_input": {"currency": "EUR", "amount": 2000, "note": None}},
    ],
)
def test_any_change_of_intent_changes_the_fingerprint(change):
    assert compute_fingerprint(**(REFUND | change)) != compute_fingerprint(**REFUND)


@pytest.mark.parametrize(
    ("value", "canonical"),
    [
        ({"b": 1, "a": [True, False, None]}, '{"a":[true,false,null],"b":1}'),
        ([2, 1], "[2,1]"),
        ({"é": "€"}, '{"é":"€"}'),
        (
            'quote" slash/ back\\ tab\t nul\x00',
            '"quote\\" slash/ back\\\\ tab\\t nul\\u0000"',
        ),
        (
            {"\U0001f600": 1, "\uffff": 2},
            '{"\uffff":2,"\U0001f600":1}',
        ),  # code point order
        (MAX_SAFE_INTEGER, "9007199254740991"),
    ],
)
def test_canonical_form(value, canonical):
    assert canonicalize(value) == canonical.encode("utf-8")


def test_unicode_is_not_normalized():
    assert canonicalize("é") != canonicalize("e\u0301")


@pytest.mark.parametrize(
    "value",
    [
        1.5,
        2000.0,
        float("nan"),
        MAX_SAFE_INTEGER + 1,
        -MAX_SAFE_INTEGER - 1,
        "\ud800",
        {1: "x"},
        {"\ud800": 1},
        b"x",
        (1, 2),
    ],
)
def test_rejects_values_without_a_canonical_form(value):
    with pytest.raises(InvalidActionInputError):
        canonicalize({"field": value})


def test_rejects_excessive_nesting():
    value = 1
    for _ in range(MAX_DEPTH):
        value = [value]
    canonicalize(value)
    with pytest.raises(InvalidActionInputError):
        canonicalize([value])


def test_error_names_the_location_but_not_the_value():
    with pytest.raises(InvalidActionInputError) as caught:
        canonicalize({"lines": [{"amount": 1234.56}]})
    assert "$.lines[0].amount" in str(caught.value)
    assert "1234" not in str(caught.value)
