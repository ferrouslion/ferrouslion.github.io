"""Strip credential-shaped text before it can reach a log or pull request."""

from __future__ import annotations

import re

_SECRET_QUERY = re.compile(
    r"(?i)\b(key|client_secret|client_id|access_token|refresh_token|token)=([^&\s]+)"
)
_BEARER = re.compile(r"(?i)\bBearer\s+\S+")
_GH_TOKEN = re.compile(r"\bgh[pousr]_[A-Za-z0-9_]+\b")
_GITHUB_PAT = re.compile(r"\bgithub_pat_[A-Za-z0-9_]+\b")
_ACCESS_TOKEN_URL = re.compile(r"x-access-token:[^@\s]+")


def redact(text: object, secrets: object = None) -> str:
    """Return ``text`` with secrets removed. Short stand-in values are ignored."""
    cleaned = text if isinstance(text, str) else str(text)
    if secrets:
        for secret in secrets:
            if isinstance(secret, str) and len(secret) >= 8 and secret in cleaned:
                cleaned = cleaned.replace(secret, "(redacted)")
    cleaned = _ACCESS_TOKEN_URL.sub("x-access-token:(redacted)", cleaned)
    cleaned = _SECRET_QUERY.sub(r"\1=(redacted)", cleaned)
    cleaned = _BEARER.sub("Bearer (redacted)", cleaned)
    cleaned = _GH_TOKEN.sub("(redacted)", cleaned)
    cleaned = _GITHUB_PAT.sub("(redacted)", cleaned)
    return cleaned


def one_line(text: object, limit: int = 300, secrets: object = None) -> str:
    """Single-line redacted text, capped so a log command cannot be broken."""
    line = " ".join(redact(text, secrets).split())
    if len(line) > limit:
        return line[: limit - 3] + "..."
    return line
