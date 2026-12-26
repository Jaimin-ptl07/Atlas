import pytest

from app.modules.actions import InvalidActionInputError
from app.modules.actions.domain.stored_input import to_stored_input
from app.shared.redaction import REDACTED


@pytest.mark.parametrize(
    ("value", "pointers", "expected"),
    [
        ({"a": 1}, [], {"a": 1}),
        ({"a": 1, "b": 2}, ["/a"], {"a": REDACTED, "b": 2}),
        ({"a": [{"b": 1}, {"b": 2}]}, ["/a/1/b"], {"a": [{"b": 1}, {"b": REDACTED}]}),
        ({"a": {"b": 1}}, ["/a", "/a/b"], {"a": REDACTED}),
        ({"a/b": 1, "m~n": 2, "": 3}, ["/a~1b", "/m~0n", "/"], dict.fromkeys(["a/b", "m~n", ""], REDACTED)),
        ({"0": 1}, ["/0"], {"0": REDACTED}),
        ({"a": 1}, [""], REDACTED),
        ({"a": None}, ["/a"], {"a": REDACTED}),
    ],
)
def test_marked_fields_are_replaced(value, pointers, expected):
    before = repr(value)
    assert to_stored_input(value, pointers) == expected
    assert repr(value) == before


@pytest.mark.parametrize("pointer", ["a", "/b", "/a/0", "/list/2", "/list/-", "/list/01", "/a~2"])
def test_pointer_without_a_match_is_an_error(pointer):
    with pytest.raises(InvalidActionInputError, match=r"sensitive_fields\[0\]"):
        to_stored_input({"a": 1, "list": [1, 2]}, [pointer])


@pytest.mark.parametrize("value", [{"a": "x\x00"}, {"x\x00": 1}, {"a": ["\x00"]}])
def test_nul_cannot_be_stored(value):
    with pytest.raises(InvalidActionInputError, match="NUL"):
        to_stored_input(value, [])


def test_nul_in_a_hidden_value_is_fine():
    assert to_stored_input({"a": "\x00"}, ["/a"]) == {"a": REDACTED}
