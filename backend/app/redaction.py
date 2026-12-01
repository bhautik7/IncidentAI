import re
from collections import Counter
from typing import Any

DEFAULT_MAX_REDACTIONS = 10

# Kinds that always block. A private key (or part of one) must never reach an LLM,
# even masked: the mask can miss lines of a cut-off key.
FAIL_CLOSED = frozenset({"private_key", "private_key_partial"})


class RedactionBlocked(Exception):
    """Too many secrets, or a private key. We do not send the text to the LLM."""

    def __init__(self, message: str, counts: dict[str, int] | None = None) -> None:
        super().__init__(message)
        self.counts = counts or {}


# Placeholders that the normalizer writes ({SECRET}, {USER}, ...). They are not secrets.
_PLACEHOLDER = r"(?:\[REDACTED[^\]]*\]|\{[A-Z_]+\})"

# Key names that say "secret". A prefix or suffix is part of the key (db_password,
# access_token, GITHUB_TOKEN_2).
_SECRET_KEY = (
    r"[\w.-]*(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key"
    r"|private[_-]?key|credential)[\w.-]*"
)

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
    # A header with no footer: the key was cut (for example, by the diff line cap).
    # Mask from the header to the end of the text.
    ("private_key_partial", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*", re.DOTALL)),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b")),
    ("github_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("aws_key", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("slack_token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("llm_key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b")),
    ("bearer", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+")),
    ("url_password", re.compile(rf"(?<=://)(?!{_PLACEHOLDER})[^/\s:@]+:[^/\s@]+(?=@)")),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    # key = value, where the key name says "secret". Keep the key, mask the value.
    # The key can be in quotes ("password": "x"). A quoted value can hold spaces.
    (
        "assignment",
        re.compile(
            rf"(?i)\b({_SECRET_KEY})([\"']?\s*[:=]\s*)(?!{_PLACEHOLDER})"
            r"(?:\"[^\"\n]*\"|'[^'\n]*'|[^\s\"',;]+)"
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


def redact_tree(value: Any) -> tuple[Any, dict[str, int]]:
    """Redact every string in a JSON-like value (dict, list, str).

    We scan the raw strings, not json.dumps output. In JSON, a newline is the two
    characters \\n, and quotes are escaped, so regexes on the dump can miss secrets.
    """
    counts: Counter[str] = Counter()

    def walk(v: Any) -> Any:
        if isinstance(v, str):
            clean, found = redact(v)
            counts.update(found)
            return clean
        if isinstance(v, dict):
            return {k: walk(item) for k, item in v.items()}
        if isinstance(v, list | tuple):
            return [walk(item) for item in v]
        return v  # numbers, bools, None

    return walk(value), dict(counts)


def _check(counts: dict[str, int], max_redactions: int) -> None:
    if blocked := FAIL_CLOSED & counts.keys():
        raise RedactionBlocked(f"found {', '.join(sorted(blocked))}", counts)
    total = sum(counts.values())
    if total > max_redactions:
        raise RedactionBlocked(f"{total} secrets found, limit is {max_redactions}", counts)


def gate(text: str, max_redactions: int = DEFAULT_MAX_REDACTIONS) -> tuple[str, dict[str, int]]:
    """Redact, then block if the text had a private key or too many secrets."""
    clean, counts = redact(text)
    _check(counts, max_redactions)
    return clean, counts


def gate_tree(
    value: Any, max_redactions: int = DEFAULT_MAX_REDACTIONS
) -> tuple[Any, dict[str, int]]:
    """gate() for a JSON-like value. Each string is scanned on its own."""
    clean, counts = redact_tree(value)
    _check(counts, max_redactions)
    return clean, counts
