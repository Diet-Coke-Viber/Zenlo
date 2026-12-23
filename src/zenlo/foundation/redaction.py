"""Best-effort removal of secrets from text that is stored or shown.

This reduces risk. It cannot detect every secret.
"""

from __future__ import annotations

import re

MASK = "[REDACTED]"

_WHOLE = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S),
    re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{40,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
)
# group 1 is kept, the secret after it is replaced
_URL = re.compile(r"([a-z][a-z0-9+.-]*://[^\s/:@'\"]+:)[^\s/@'\"]+(?=@)", re.I)
_QUOTED = re.compile(
    r"((?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key)\w*[\"']?\s*[:=]\s*)"
    r"(\"[^\"\n]{4,}\"|'[^'\n]{4,}')",
    re.I,
)
_PROSE = re.compile(r"(\b(?:password|passwd|pwd)\b\s*(?:is|:|=)\s*)(?![\"'\[])\S{4,}", re.I)


def _keep_lines(match: re.Match[str]) -> str:
    return MASK + "\n" * match.group(0).count("\n")


def redact(text: str) -> str:
    """Return *text* with likely secrets masked. Line count never changes."""
    for pattern in _WHOLE:
        text = pattern.sub(_keep_lines, text)
    text = _URL.sub(lambda m: m.group(1) + MASK, text)
    text = _QUOTED.sub(lambda m: m.group(1) + m.group(2)[0] + MASK + m.group(2)[0], text)
    return _PROSE.sub(lambda m: m.group(1) + MASK, text)
