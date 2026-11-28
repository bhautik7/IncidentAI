from app.normalizer import fingerprint, normalize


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
