from backend.documind.security import (
    _decode_access_token,
    create_access_token,
    hash_password,
    verify_password,
)


def test_password_hash_verifies_only_original_password():
    stored_hash = hash_password("correct horse battery staple")

    assert verify_password("correct horse battery staple", stored_hash)
    assert not verify_password("incorrect password", stored_hash)


def test_access_token_round_trip_and_tamper_detection():
    token = create_access_token("user-123")

    assert _decode_access_token(token) == "user-123"
    payload, signature = token.split(".")
    altered_token = f"{payload[:-1]}{'A' if payload[-1] != 'A' else 'B'}.{signature}"

    try:
        _decode_access_token(altered_token)
    except Exception as error:
        assert getattr(error, "status_code", None) == 401
    else:
        raise AssertionError("Tampered access token was accepted")
