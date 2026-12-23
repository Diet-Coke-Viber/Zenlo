import pytest

from zenlo.foundation.redaction import MASK, redact


@pytest.mark.parametrize(
    "text,secret",
    [
        ('DB="postgres://admin:hunter2pass@db.local/x"', "hunter2pass"),
        ('AWS = "AKIAIOSFODNN7EXAMPLE"', "AKIAIOSFODNN7EXAMPLE"),
        ("# TODO: password is Sup3rSecret!", "Sup3rSecret"),
        ('api_key: "abc123def456"', "abc123def456"),
        ("-----BEGIN PRIVATE KEY-----\nMIIabc\n-----END PRIVATE KEY-----", "MIIabc"),
    ],
)
def test_masks(text, secret):
    out = redact(text)
    assert secret not in out and MASK in out
    assert out.count("\n") == text.count("\n")


@pytest.mark.parametrize("text", ["def get_token(user):", "token = load_token()", "password: str"])
def test_leaves_code_alone(text):
    assert redact(text) == text
