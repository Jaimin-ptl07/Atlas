import pytest

from app.shared.auth.credentials import generate_api_key, parse_api_key, secret_matches


def test_generated_key_round_trips():
    for _ in range(50):  # secrets may contain "_" and "-"
        key_id, full_key, stored = generate_api_key()
        parsed_id, secret = parse_api_key(full_key)
        assert parsed_id == key_id
        assert secret_matches(secret, stored)
        assert not secret_matches(secret[::-1] + "x", stored)
        assert secret not in stored


@pytest.mark.parametrize("value", ["", "atlas_", "atlas_x_y", f"atlas_{'0' * 32}_short", "é" * 80])
def test_malformed_keys(value):
    assert parse_api_key(value) is None
