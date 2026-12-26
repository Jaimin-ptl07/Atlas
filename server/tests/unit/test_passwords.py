from app.shared.auth.passwords import UNKNOWN_USER_HASH, hash_password, password_matches
from app.shared.auth.principal import Role


def test_password_hashing():
    stored = hash_password("correct horse")
    assert password_matches("correct horse", stored)
    assert not password_matches("correct horsf", stored)
    assert stored != hash_password("correct horse")
    assert "correct" not in stored
    assert not password_matches("", UNKNOWN_USER_HASH)


def test_roles_are_cumulative():
    assert Role.ADMINISTRATOR.includes(Role.OPERATOR)
    assert Role.OPERATOR.includes(Role.OPERATOR)
    assert not Role.DEVELOPER.includes(Role.OPERATOR)
