import hashlib
import re
from dataclasses import dataclass

# Order is important: mask secrets first, then make the template.
SECRET_PATTERNS = [
    # A private key header means the rest is key material. DOTALL: a "line" can hold
    # real newlines (for example, a stack trace or a JSON value).
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*", re.DOTALL), "{PRIVATE_KEY}"),
    (re.compile(r"(?i)\bbearer\s+\S+"), "Bearer {SECRET}"),
    (re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]+"), "{JWT}"),
    # Provider tokens with no key name in front. Same list as app/redaction.py.
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "{AWS_KEY}"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b"), "{TOKEN}"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"), "{TOKEN}"),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"), "{TOKEN}"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"), "{TOKEN}"),
    (re.compile(r"(\w+://)[^:/\s]+:[^@\s]+@"), r"\1{USER}:{SECRET}@"),
    # key=value or "key": "value". The key can have a prefix or suffix (db_password,
    # access_token). A quoted value can hold spaces. We keep the key and its separator.
    (
        re.compile(
            r"(?i)\b([\w.-]*(?:api[_-]?key|apikey|password|passwd|pwd|secret|token"
            r"|access[_-]?key|private[_-]?key|credential)[\w.-]*)"
            r"([\"']?\s*[=:]\s*)(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)"
        ),
        r"\1\2{SECRET}",
    ),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "{EMAIL}"),
]

VARIABLE_PATTERNS = [
    (
        re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I),
        "{UUID}",
    ),
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b"), "{IP}"),
    (re.compile(r"\b0x[0-9a-f]+\b|\b[0-9a-f]{16,}\b", re.I), "{HEX}"),
    (re.compile(r"\b\d+\b"), "{NUM}"),
]

# status 500, status=500, status_code=500, http_status: 503, statusCode: 500,
# HTTP/1.1 503 and access logs: "GET / HTTP/1.1" 503
STATUS_RE = re.compile(
    r"(?i)(?:\b(?:http[_-]?)?status(?:[_-]?code)?\D{0,3}"
    r'|\bHTTP/\d(?:\.\d)?"?\s+)'
    r"([1-5]\d{2})\b"
)


@dataclass(frozen=True)
class Normalized:
    masked: str  # original line, secrets removed
    template: str  # masked line, variable parts replaced
    http_status_code: int | None


def mask_secrets(line: str) -> str:
    for pattern, repl in SECRET_PATTERNS:
        line = pattern.sub(repl, line)
    return line


def normalize(line: str) -> Normalized:
    masked = mask_secrets(line)
    match = STATUS_RE.search(masked)
    status = int(match.group(1)) if match else None
    template = masked
    for pattern, repl in VARIABLE_PATTERNS:
        template = pattern.sub(repl, template)
    return Normalized(masked=masked, template=template, http_status_code=status)


def fingerprint(service: str, environment: str, n: Normalized) -> str:
    key = f"{service}|{environment}|{n.http_status_code}|{n.template}"
    return hashlib.sha256(key.encode()).hexdigest()
