import pytest

from app.redaction import RedactionBlocked, gate, gate_tree, redact, redact_tree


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
    body = "MIIEowIBAAKCAQEA1234"
    text = f"-----BEGIN RSA PRIVATE KEY-----\n{body}\n-----END RSA PRIVATE KEY-----"
    out, counts = redact(text)
    assert body not in out
    assert counts == {"private_key": 1}


def test_cut_private_key_is_masked_and_blocks():
    text = "+-----BEGIN PRIVATE KEY-----\n+MIIEowIBAAKCAQEA\n+more key"  # no END line
    out, counts = redact(text)
    assert "MIIEow" not in out
    assert "more key" not in out
    assert counts == {"private_key_partial": 1}
    with pytest.raises(RedactionBlocked) as err:
        gate(text, max_redactions=100)  # always blocks, whatever the limit
    assert err.value.counts == {"private_key_partial": 1}


@pytest.mark.parametrize(
    "text, secret",
    [
        ('{"password": "hunter2"}', "hunter2"),
        ("{'api_key': 'abc123'}", "abc123"),
        ('"db_password":"s3cr3t pass"', "s3cr3t pass"),
        ("access_token=tok_123", "tok_123"),
        ("GITHUB_TOKEN_2 = ghx_123", "ghx_123"),
        ("aws_access_key: AbCdEf", "AbCdEf"),
    ],
)
def test_quoted_and_prefixed_keys_are_masked(text, secret):
    out, counts = redact(text)
    assert secret not in out
    assert counts == {"assignment": 1}


def test_normalizer_placeholders_are_not_secrets():
    text = "token={SECRET} postgres://{USER}:{SECRET}@db password=[REDACTED:assignment]"
    out, counts = redact(text)
    assert out == text
    assert counts == {}


def test_tree_scans_each_string_and_keeps_shape():
    value = {"files": [{"name": "a.py", "patch": '+"password": "x1"\n+ok'}], "n": 3}
    clean, counts = redact_tree(value)
    assert clean == {
        "files": [{"name": "a.py", "patch": '+"password": [REDACTED:assignment]\n+ok'}],
        "n": 3,
    }
    assert counts == {"assignment": 1}


def test_gate_tree_blocks_over_the_limit():
    value = [f"token=t{i}" for i in range(5)]
    with pytest.raises(RedactionBlocked):
        gate_tree(value, max_redactions=4)
    clean, counts = gate_tree(value, max_redactions=5)
    assert counts == {"assignment": 5}


def test_gate_blocks_when_too_many_secrets():
    text = "\n".join(f"key{i}=AKIA{'A' * 16}" for i in range(20))
    with pytest.raises(RedactionBlocked):
        gate(text, max_redactions=10)


def test_gate_returns_clean_text():
    out, counts = gate("pool_size = 2", max_redactions=10)
    assert out == "pool_size = 2"
    assert counts == {}
