import pytest

from app.normalizer import fingerprint, normalize
from app.redaction import redact


def test_status_codes_give_different_fingerprints():
    a = normalize("GET /orders failed with status 404")
    b = normalize("GET /orders failed with status 500")
    assert a.http_status_code == 404
    assert b.http_status_code == 500
    assert fingerprint("pay", "prod", a) != fingerprint("pay", "prod", b)


def test_lines_that_differ_only_in_uuid_match():
    a = normalize("Order 3f2b8c1e-1d2a-4f5b-9c3d-7e8f9a0b1c2d not found")
    b = normalize("Order 9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d not found")
    assert a.template == b.template
    assert fingerprint("pay", "prod", a) == fingerprint("pay", "prod", b)


SECRETS = [
    "Authorization: Bearer abc123def456ghi789",
    "token eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.sig123abc",
    "key AKIAIOSF•••••••••••• used",
    "db postgresql://admin:SuperSecret1@db:5432/app",
    "api_key=sk_live_1234567890",
    "user bhautik@example.com logged in",
]


def test_no_secret_stays_in_output():
    for line in SECRETS:
        out = normalize(line).masked
        for bad in [
            "abc123def456",
            "eyJhbGci",
            "AKIAIOSFODNN7",
            "SuperSecret1",
            "sk_live_1234567890",
            "bhautik@example.com",
        ]:
            assert bad not in out, f"{bad} leaked in: {out}"


@pytest.mark.parametrize(
    "line, secret",
    [
        ("db_password=hunter2 failed", "hunter2"),
        ("access_token: abc.def failed", "abc.def"),
        ('{"password": "my secret", "user": "x"}', "my secret"),
        ("{'client_secret': 'zzz'}", "zzz"),
        ("key -----BEGIN RSA PRIVATE KEY----- MIIEowIBAAKCAQEA", "MIIEow"),
        ('{"k": "-----BEGIN PRIVATE KEY-----\nline1\nMIIEow\n"}', "MIIEow"),  # real newlines
        ("push with ghp_" + "a" * 36, "ghp_aaaa"),
        ("pat github_pat_" + "b" * 22, "github_pat_bbb"),
        ("creds ASIA" + "C" * 16, "ASIACCCC"),
        ("slack xoxb-1234567890-abc", "xoxb-1234567890"),
        ("llm sk-" + "d" * 24, "sk-dddd"),
    ],
)
def test_prefixed_quoted_and_pem_secrets_are_masked(line, secret):
    n = normalize(line)
    assert secret not in n.masked
    assert secret not in n.template


def test_masked_output_passes_the_llm_gate():
    """What ingest stores must never trip the redaction gate later."""
    for line in [*SECRETS, "db_password=x", '"token": "y"']:
        _, counts = redact(normalize(line).template)
        assert counts == {}, f"{line!r} -> {normalize(line).template!r}"


@pytest.mark.parametrize(
    "line, code",
    [
        ("GET /x status 500", 500),
        ("status=503 upstream", 503),
        ("status_code=500 path=/pay", 500),
        ("http_status: 502", 502),
        ('{"statusCode": 504}', 504),
        ('"GET /pay HTTP/1.1" 503 12', 503),
        ("took 500 ms", None),
    ],
)
def test_status_code_forms(line, code):
    assert normalize(line).http_status_code == code
