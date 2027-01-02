"""Keeps secrets out of everything the AI, the screen, the database and the logs get to see."""
from __future__ import annotations

import os
import re
from typing import Any

HIDDEN = "[secret removed]"
PATTERNS = [re.compile(p) for p in (
    r"gh[pousr]_[A-Za-z0-9]{20,}", r"github_pat_[A-Za-z0-9_]{20,}", r"gsk_[A-Za-z0-9]{20,}", r"sk-[A-Za-z0-9_-]{20,}",
    r"AIza[A-Za-z0-9_-]{30,}", r"(?:AKIA|ASIA)[A-Z0-9]{16}", r"xox[abprs]-[A-Za-z0-9-]{10,}",
    r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}",
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)",
    r"(?<=://)[^\s/:@'\"]+:[^\s/@'\"]+(?=@)",                # user:password@ in an address
)]
# password = "abc…": only quoted or .env-style values, so that ordinary code stays readable
ASSIGNED = re.compile(r"(?i)((?:password|passwd|secret|token|api_?key|access_?key|private_?key|totp|client_?id|pin)"
                      r"\w*[\"']?\s*[:=]\s*)([\"'])([^\"'\s{}$<>]{8,})\2")
ENV_LINE = re.compile(r"(?m)^(\s*[A-Z0-9_]*(?:PASSWORD|SECRET|TOKEN|API_?KEY|PRIVATE_?KEY|TOTP)[A-Z0-9_]*=)([^\s#]{8,})")
SECRET_NAME = re.compile(r"(?i)(PASSWORD|PASSWD|SECRET|TOKEN|KEY|TOTP|CREDENTIAL|APP_PIN|DATABASE_URL|_HASH)")


def _own_secrets() -> list[str]:
    """The values this server itself holds, in case a tool ever comes across one."""
    return [v for k, v in os.environ.items() if SECRET_NAME.search(k) and len(v) >= 8 and not os.path.exists(v)]


def redact(text: str) -> str:
    for value in _own_secrets():
        text = text.replace(value, HIDDEN)
    for pattern in PATTERNS:
        text = pattern.sub(HIDDEN, text)
    text = ASSIGNED.sub(lambda m: f"{m[1]}{m[2]}{HIDDEN}{m[2]}", text)
    return ENV_LINE.sub(lambda m: m[1] + HIDDEN, text)


def redact_data(value: Any) -> Any:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {k: redact_data(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_data(v) for v in value]
    return value


def has_secret(text: str) -> bool:
    return redact(text) != text
