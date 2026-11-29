import pytest

from app.redaction import RedactionBlocked, gate, redact


def test_masks_known_secrets():
    text = (
        "token=ghp_" + "a" * 36 + "\n"
        "aws AKIA" + "A" * 16 + "\n"
        "mail bhautik@example.com\n"
        "Authorization: Bearer abc.def.ghi\n"
        "password = hunter2\n"
    )
    out, counts = redact(text)
    assert "ghp_" not in out
    assert "AKIA" not in out
    assert "@example.com" not in out
    assert "hunter2" not in out
    assert "abc.def.ghi" not in out
    assert counts["github_token"] == 1
    assert counts["aws_key"] == 1


def test_clean_text_is_unchanged():
    text = "DB timeout after {NUM} ms in app/db.py"
    out, counts = redact(text)
    assert out == text
    assert counts == {}


def test_private_key_block_is_removed():
    text = "-----BEGIN RSA PRIVATE KEY-----•••••••••••••••-----END RSA PRIVATE KEY-----"
    out, counts = redact(text)
    assert "MIIEow" not in out
    assert counts["private_key"] == 1


def test_gate_blocks_when_too_many_secrets():
    text = "\n".join(f"key{i}=AKIA{'A' * 16}" for i in range(20))
    with pytest.raises(RedactionBlocked):
        gate(text, max_redactions=10)


def test_gate_returns_clean_text():
    out, counts = gate("pool_size = 2", max_redactions=10)
    assert out == "pool_size = 2"
    assert counts == {}
