import re
from collections import Counter

DEFAULT_MAX_REDACTIONS = 10


class RedactionBlocked(Exception):
    """Too many secrets in the text. We do not send it to the LLM."""


# Order is important: specific patterns first, generic patterns last.
# Each regex is compiled one time, when the module loads.
PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "private_key",
        re.compile(
            r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----",
            re.DOTALL,
        ),
    ),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b")),
    ("github_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("aws_key", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("slack_token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("llm_key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b")),
    ("bearer", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+")),
    ("url_password", re.compile(r"(?<=://)[^/\s:@]+:[^/\s@]+(?=@)")),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    # key = value, where the key name says "secret". Keep the key, mask the value.
    (
        "assignment",
        re.compile(
            r"(?i)\b([\w.-]*(?:password|passwd|pwd|secret|token|api[_-]?key)[\w.-]*)"
            r"(\s*[:=]\s*)(?!\[REDACTED)([\"']?)[^\s\"',;]+\3"
        ),
    ),
]


def redact(text: str) -> tuple[str, dict[str, int]]:
    """Mask secrets. Return the clean text and how many of each kind we masked."""
    counts: Counter[str] = Counter()
    for name, pattern in PATTERNS:
        if name == "assignment":
            repl = rf"\1\2[REDACTED:{name}]"
        else:
            repl = f"[REDACTED:{name}]"
        text, n = pattern.subn(repl, text)
        if n:
            counts[name] += n
    return text, dict(counts)


def gate(text: str, max_redactions: int = DEFAULT_MAX_REDACTIONS) -> tuple[str, dict[str, int]]:
    """Redact, then block if the text had too many secrets."""
    clean, counts = redact(text)
    total = sum(counts.values())
    if total > max_redactions:
        raise RedactionBlocked(f"{total} secrets found, limit is {max_redactions}")
    return clean, counts
