"""Sanitização de texto/payloads antes de persistir (sem segredos)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

REDACTED = "[REDACTED]"

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?i)\bauthorization\b\s*[:=]\s*(?:Bearer|Basic|Token)\s+['\"]?([^\s'\"]+)"
    ),
    re.compile(
        r"(?i)\b(api[_-]?key|access[_-]?token|auth[_-]?token|bearer|secret|"
        r"password|passwd|token|authorization)\b\s*[:=]\s*['\"]?([^\s'\"]+)"
    ),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]+=*"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bxai-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bOR_[A-Za-z0-9]{16,}\b"),
    re.compile(r"\btvly-[A-Za-z0-9_-]{8,}\b"),
    # Prefixo amplo de env vars (TAVILY_, MQTT_, DATABASE_, REDIS_, *_DSN, *_URL com senha).
    re.compile(
        r"(?i)\b((?:YBY_|OPENROUTER_|XAI_|OPENAI_|ANTHROPIC_|AWS_|GITHUB_|TAVILY_|"
        r"MQTT_|DEEPGRAM_|HF_|HUGGINGFACE_)?"
        r"(?:API_KEY|TOKEN|SECRET|PASSWORD|PASSWD|DSN))\s*=\s*([^\s]+)"
    ),
    re.compile(
        r"(?i)\b((?:DATABASE_URL|YBY_DATABASE_URL|YBY_PGVECTOR_DSN|YBY_REDIS_URL|"
        r"REDIS_URL|MQTT_PASSWORD|MQTT_USERNAME))\s*=\s*([^\s]+)"
    ),
    # Credenciais embutidas em URLs: scheme://user:password@host
    re.compile(
        r"(?i)\b((?:postgres(?:ql)?|mysql|mongodb|redis|amqp|mqtt)s?)://"
        r"([^:\s/@]+):([^@\s/]+)@"
    ),
)

_COMBINED_SECRET_PATTERN = re.compile(
    "|".join(
        pattern.pattern.replace("(?i)", "")
        for pattern in _SECRET_PATTERNS
    ),
    re.IGNORECASE,
)

_FORBIDDEN_KEYS = frozenset(
    {
        "api_key",
        "apikey",
        "access_token",
        "auth_token",
        "authorization",
        "bearer",
        "password",
        "passwd",
        "secret",
        "token",
        "openai_api_key",
        "openrouter_api_key",
        "xai_api_key",
        "yby_cloud_api_key",
        "yby_grok_api_key",
    }
)


@dataclass(frozen=True)
class SanitizeTextResult:
    """Texto sanitizado e número de redações aplicadas."""

    text: str
    redactions: int


def sanitize_text(text: str) -> str:
    """Remove valores de segredos em texto livre."""

    return sanitize_text_with_count(text).text


def sanitize_text_with_count(text: str) -> SanitizeTextResult:
    """Remove valores de segredos em texto livre e conta as redações."""

    if not text:
        return SanitizeTextResult(text=text, redactions=0)

    out, redactions = _COMBINED_SECRET_PATTERN.subn(_replace_match, text)

    return SanitizeTextResult(text=out, redactions=redactions)


def _replace_match(match: re.Match[str]) -> str:
    matched = match.group(0)

    # URL com user:password@ → preserva scheme://user:[REDACTED]@
    url_cred = re.match(
        r"(?i)^((?:postgres(?:ql)?|mysql|mongodb|redis|amqp|mqtt)s?)://"
        r"([^:\s/@]+):([^@\s/]+)@",
        matched,
    )
    if url_cred:
        return f"{url_cred.group(1)}://{url_cred.group(2)}:{REDACTED}@"

    if "=" in matched:
        prefix, _, _ = matched.partition("=")
        return f"{prefix}={REDACTED}"

    if ":" in matched:
        prefix, _, _ = matched.partition(":")
        return f"{prefix}: {REDACTED}"

    return REDACTED


def sanitize_value(value: Any) -> Any:
    """Recursivo: dict/list/str; chaves proibidas viram REDACTED."""

    if isinstance(value, str):
        return sanitize_text(value)
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            key_str = str(key)
            if key_str.casefold().replace("-", "_") in _FORBIDDEN_KEYS:
                cleaned[key_str] = REDACTED
            else:
                cleaned[key_str] = sanitize_value(item)
        return cleaned
    if isinstance(value, list):
        return [sanitize_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(sanitize_value(item) for item in value)
    return value
