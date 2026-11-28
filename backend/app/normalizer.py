import hashlib
import re
from dataclasses import dataclass

# Order is important: mask secrets first, then make the template.
SECRET_PATTERNS = [
    (re.compile(r"(?i)\bbearer\s+\S+"), "Bearer {SECRET}"),
    (re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]+"), "{JWT}"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "{AWS_KEY}"),
    (re.compile(r"(\w+://)[^:/\s]+:[^@\s]+@"), r"\1{USER}:{SECRET}@"),
    (
        re.compile(r"(?i)\b(api_key|apikey|password|passwd|secret|token)\s*[=:]\s*\S+"),
        r"\1={SECRET}",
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

STATUS_RE = re.compile(r"(?i)\bstatus\D{0,3}([1-5]\d{2})\b")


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
