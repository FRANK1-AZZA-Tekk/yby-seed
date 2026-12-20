"""Middleware de redação local (regex + entropia).

Roda antes de qualquer payload de texto sair para provedores externos.
Nunca registra o valor original — só a categoria e a contagem.
Placeholders reversíveis ficam só em memória local (`ScrubResult.restore_map`).
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from loguru import logger

from src.yby_seed.flags import flag_enabled

# Categorias estáveis usadas em testes e telemetria (sem o valor redigido).
CAT_API_KEY = "api_key"
CAT_ENV_SECRET = "env_secret"
CAT_CPF = "cpf"
CAT_CNPJ = "cnpj"
CAT_CREDIT_CARD = "credit_card"
CAT_OTP = "otp"
CAT_PASSWORD = "password"
CAT_HIGH_ENTROPY = "high_entropy"

_PLACEHOLDER = "[REDACTED_{kind}]"

_API_KEY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}\b"),
    re.compile(r"\bxai-[A-Za-z0-9_\-]{16,}\b"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]+=*"),
    re.compile(r"\bnvapi-[A-Za-z0-9_\-]{16,}\b"),
)

_ENV_SECRET_RE = re.compile(
    r"(?i)\b((?:[A-Z][A-Z0-9_]*_)?(?:SECRET|TOKEN|PASSWORD|PASSWD|API_KEY|APIKEY)"
    r"|OPENROUTER_API_KEY|OPENAI_API_KEY|GEMINI_API_KEY|NVIDIA_API_KEY)"
    r"\s*[=:]\s*['\"]?([^\s'\"]+)"
)

_PASSWORD_RE = re.compile(
    r"(?i)\b(?:senha|password|passwd|pwd)\b(?:\s+(?:é|e|is))?\s*[:=]?\s*['\"]?([^\s'\"]{4,})"
)

_OTP_CONTEXT_RE = re.compile(
    r"(?i)(?:senha|password|c[oó]digo|code|otp|token|2fa|verifica(?:ção|cao)?)"
    r".{0,24}?\b(\d{6})\b"
    r"|"
    r"\b(\d{6})\b.{0,24}?"
    r"(?:senha|password|c[oó]digo|code|otp|token|2fa)"
)

_CPF_RE = re.compile(r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b")
_CNPJ_RE = re.compile(r"\b\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}\b")
_CARD_RE = re.compile(r"(?<!\d)(?:\d[ \-]?){12,18}\d(?!\d)")
_HIGH_ENTROPY_RE = re.compile(r"\b[A-Za-z0-9_\-+/=]{32,}\b")

_ENTROPY_MIN = 4.0


@dataclass
class ScrubResult:
    """Texto sanitizado, contagens por categoria e mapa local reversível."""

    sanitized_text: str
    redactions_count: dict[str, int] = field(default_factory=dict)
    restore_map: dict[str, str] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return sum(self.redactions_count.values())


def scrub_enabled(environ: Mapping[str, str] | None = None) -> bool:
    """YBY_SCRUBBER=0 desliga a camada (padrão ligado)."""

    return flag_enabled("YBY_SCRUBBER", default=True, environ=environ)


def scrub_text(
    text: str,
    *,
    environ: Mapping[str, str] | None = None,
    reversible: bool = True,
) -> ScrubResult:
    """Detecta e mascara dados sensíveis. Não loga o valor original."""

    if not text:
        return ScrubResult(sanitized_text="")
    if not scrub_enabled(environ):
        return ScrubResult(sanitized_text=text)

    counts: dict[str, int] = {}
    restore: dict[str, str] = {}
    out = text
    seq = 0

    def _mark(kind: str, original: str) -> str:
        nonlocal seq
        seq += 1
        token = _PLACEHOLDER.format(kind=kind.upper())
        if reversible:
            unique = f"[REDACTED_{kind.upper()}_{seq}]"
            restore[unique] = original
            token = unique
        counts[kind] = counts.get(kind, 0) + 1
        return token

    def _sub_pattern(pattern: re.Pattern[str], kind: str, current: str) -> str:
        def repl(match: re.Match[str]) -> str:
            return _mark(kind, match.group(0))

        return pattern.sub(repl, current)

    for pattern in _API_KEY_PATTERNS:
        out = _sub_pattern(pattern, CAT_API_KEY, out)

    def _env_repl(match: re.Match[str]) -> str:
        prefix = match.group(1)
        value = match.group(2)
        return f"{prefix}={_mark(CAT_ENV_SECRET, value)}"

    out = _ENV_SECRET_RE.sub(_env_repl, out)

    def _pwd_repl(match: re.Match[str]) -> str:
        whole = match.group(0)
        secret = match.group(1)
        return whole[: -len(secret)] + _mark(CAT_PASSWORD, secret)

    out = _PASSWORD_RE.sub(_pwd_repl, out)

    def _otp_repl(match: re.Match[str]) -> str:
        code = match.group(1) or match.group(2)
        if not code:
            return match.group(0)
        return match.group(0).replace(code, _mark(CAT_OTP, code), 1)

    out = _OTP_CONTEXT_RE.sub(_otp_repl, out)

    def _cpf_repl(match: re.Match[str]) -> str:
        raw = match.group(0)
        digits = re.sub(r"\D", "", raw)
        if not _cpf_valid(digits):
            return raw
        return _mark(CAT_CPF, raw)

    out = _CPF_RE.sub(_cpf_repl, out)

    def _cnpj_repl(match: re.Match[str]) -> str:
        raw = match.group(0)
        digits = re.sub(r"\D", "", raw)
        if not _cnpj_valid(digits):
            return raw
        return _mark(CAT_CNPJ, raw)

    out = _CNPJ_RE.sub(_cnpj_repl, out)

    def _card_repl(match: re.Match[str]) -> str:
        raw = match.group(0)
        digits = re.sub(r"\D", "", raw)
        if not (13 <= len(digits) <= 19) or not _luhn_ok(digits):
            return raw
        return _mark(CAT_CREDIT_CARD, raw)

    out = _CARD_RE.sub(_card_repl, out)

    def _entropy_repl(match: re.Match[str]) -> str:
        raw = match.group(0)
        if raw.startswith("[REDACTED_"):
            return raw
        if _shannon_entropy(raw) < _ENTROPY_MIN:
            return raw
        if not _looks_like_secret_token(raw):
            return raw
        return _mark(CAT_HIGH_ENTROPY, raw)

    out = _HIGH_ENTROPY_RE.sub(_entropy_repl, out)

    if counts:
        # Só categorias e totais — nunca o valor original.
        logger.info(
            "scrubber: {} redação(ões) {}",
            sum(counts.values()),
            dict(counts),
        )

    return ScrubResult(sanitized_text=out, redactions_count=counts, restore_map=restore)


def restore_text(result: ScrubResult) -> str:
    """Reverte placeholders usando o mapa em memória local."""

    text = result.sanitized_text
    for token, original in result.restore_map.items():
        text = text.replace(token, original)
    return text


def _shannon_entropy(value: str) -> float:
    if not value:
        return 0.0
    freq: dict[str, int] = {}
    for char in value:
        freq[char] = freq.get(char, 0) + 1
    length = len(value)
    return -sum((count / length) * math.log2(count / length) for count in freq.values())


def _looks_like_secret_token(value: str) -> bool:
    # snake_case / ids de teste e trechos de path não são segredo.
    if "_" in value and value == value.lower():
        return False
    has_upper = any(c.isupper() for c in value)
    has_lower = any(c.islower() for c in value)
    has_digit = any(c.isdigit() for c in value)
    if has_upper and has_lower and has_digit:
        return True
    return any(c in "+/=" for c in value) and has_digit


def _luhn_ok(digits: str) -> bool:
    total = 0
    reverse = digits[::-1]
    for index, char in enumerate(reverse):
        number = int(char)
        if index % 2 == 1:
            number *= 2
            if number > 9:
                number -= 9
        total += number
    return total % 10 == 0


def _cpf_valid(digits: str) -> bool:
    if len(digits) != 11 or digits == digits[0] * 11:
        return False
    nums = [int(c) for c in digits]
    total = sum((10 - i) * nums[i] for i in range(9))
    check = (total * 10) % 11
    if check == 10:
        check = 0
    if check != nums[9]:
        return False
    total = sum((11 - i) * nums[i] for i in range(10))
    check = (total * 10) % 11
    if check == 10:
        check = 0
    return check == nums[10]


def _cnpj_valid(digits: str) -> bool:
    if len(digits) != 14 or digits == digits[0] * 14:
        return False
    nums = [int(c) for c in digits]
    weights_1 = (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
    weights_2 = (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
    total = sum(n * w for n, w in zip(nums[:12], weights_1, strict=True))
    check = 11 - (total % 11)
    if check >= 10:
        check = 0
    if check != nums[12]:
        return False
    total = sum(n * w for n, w in zip(nums[:13], weights_2, strict=True))
    check = 11 - (total % 11)
    if check >= 10:
        check = 0
    return check == nums[13]
