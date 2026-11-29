"""Memória automática local para o comando `ask` (vault Obsidian + D10)."""

from __future__ import annotations

import os
import re
import sys
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Literal

from src.memory.vault import Vault, VaultError, vault_from_env
from src.safety.policy import _SENSITIVE_FLOOR, Decision
from src.security.cloud_sanitizer import sanitize_for_cloud

MemoryCategory = Literal["lembrete", "decisao", "preferencia", "fato"]

VOICE_SAVED_CONFIRMATION = "Nota gravada na memória."

_DISABLED_VALUES = frozenset({"0", "false", "no", "off", "nao", "não"})
_MAX_SUMMARY_CHARS = 280
_MAX_SLUG_CHARS = 36

_CASUAL_EXACT = frozenset(
    {
        "oi",
        "ola",
        "olá",
        "eae",
        "e ai",
        "e aí",
        "opa",
        "fala",
        "salve",
        "bom dia",
        "boa tarde",
        "boa noite",
        "tudo bem",
        "como vai",
        "obrigado",
        "obrigada",
        "valeu",
        "vlw",
        "ok",
        "okay",
        "beleza",
        "certo",
        "entendi",
        "tchau",
        "ate mais",
        "até mais",
        "teste",
        "test",
        "hi",
        "hello",
        "hey",
        "thanks",
        "thank you",
        "bye",
    }
)

_EPHEMERAL_PROMPT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bque\s+horas?\s+(?:são|sao|é|e)\b", re.IGNORECASE),
    re.compile(r"\bqual\s+(?:é|e)\s+a\s+(?:hora|data)\b", re.IGNORECASE),
    re.compile(r"\bque\s+dia\s+(?:é|e)\s+hoje\b", re.IGNORECASE),
    re.compile(
        r"\b(?:como\s+est[áa]\s+o\s+tempo|vai\s+chover|previs[ãa]o\s+do\s+tempo|qual\s+a\s+temperatura)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bwhat\s+(?:time|day)\s+is\s+it\b", re.IGNORECASE),
)

_CATEGORY_PATTERNS: tuple[tuple[MemoryCategory, re.Pattern[str]], ...] = (
    (
        "lembrete",
        re.compile(
            r"\b(?:"
            r"lembre[\s-]?me|me\s+lembr[ae]|lembra\s+de|"
            r"n[ãa]o\s+esquec\w*|"
            r"anot[ae]\s+(?:que|a[íi]|isso)|"
            r"guard[ae]\s+(?:que|isso|na\s+mem[óo]ria)|"
            r"memoriz[ae]|"
            r"registr[ae]\s+(?:que|isso)|"
            r"preciso\s+(?:lembrar|fazer\s+tod[oa]|entregar|pagar|revisar)|"
            r"todo\s+dia|toda\s+(?:semana|segunda|ter[çc]a|quarta|quinta|sexta|s[áa]bado|domingo)|"
            r"remind\s+me|don't\s+forget"
            r")\b",
            re.IGNORECASE,
        ),
    ),
    (
        "decisao",
        re.compile(
            r"\b(?:"
            r"decidi(?:mos)?|"
            r"vamos\s+(?:usar|adotar|manter|seguir|escolher|migrar)|"
            r"definimos|escolhi(?:mos)?|adotamos|"
            r"ficou\s+(?:decidido|definido)|"
            r"opt(?:ei|amos)\s+por|"
            r"a\s+decis[ãa]o\s+(?:[ée]|foi)|"
            r"we\s+decided|i\s+decided"
            r")\b",
            re.IGNORECASE,
        ),
    ),
    (
        "preferencia",
        re.compile(
            r"\b(?:"
            r"prefiro|minha\s+prefer[êe]ncia|"
            r"gosto\s+(?:mais\s+)?de|n[ãa]o\s+gosto\s+de|"
            r"sempre\s+uso|costumo\s+usar|curto\s+mais|"
            r"favorit[oa]\s+(?:[ée]|foi)|"
            r"i\s+prefer"
            r")\b",
            re.IGNORECASE,
        ),
    ),
    (
        "fato",
        re.compile(
            r"\b(?:"
            r"meu\s+nome\s+[ée]|me\s+chamo|moro\s+em|"
            r"trabalho\s+(?:com|na|no|em)|"
            r"meu\s+(?:projeto|servidor|pc|hub|setup|ambiente|sistema|banco|email|e-mail|telefone|cpf)\b|"
            r"minha\s+(?:configura[çc][ãa]o|m[áa]quina|gpu|placa|equipe|empresa|rotina|stack|senha|chave)\b|"
            r"nossa\s+(?:arquitetura|stack|equipe|meta)\b|"
            r"my\s+name\s+is|i\s+live\s+in|i\s+work\s+(?:with|at|on)"
            r")\b",
            re.IGNORECASE,
        ),
    ),
)

_EXTRA_SENSITIVE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "secret",
        re.compile(
            r"\b(?:senha|passphrase|chave\s+privada|private\s+key|seed\s+phrase)\b"
            r"(?:\s+(?:[ée]|e|do|da|de)\s+\S+|\s*[:=]\s*\S+)",
            re.IGNORECASE,
        ),
    ),
    (
        "pix",
        re.compile(
            r"\b(?:chave\s+pix|copia\s+e\s+cola|000201|br\.gov\.bcb\.pix)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "card",
        re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b"),
    ),
    (
        "card",
        re.compile(
            r"\b(?:cart[ãa]o\s+de\s+cr[ée]dito|cvv|c[óo]digo\s+de\s+seguran[çc]a)\b",
            re.IGNORECASE,
        ),
    ),
)

_ACK_PREFIX = re.compile(
    r"^(?:ok|okay|certo|entendido|anotado|combinado|perfeito|beleza|registrado|claro|sim)\b[!,.\s-]*",
    re.IGNORECASE,
)

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_TOKEN_SPLIT = re.compile(r"[^\s,;()\"'`]+")


@dataclass(frozen=True)
class MemoryCandidate:
    """Conteúdo classificado como memorizável."""

    category: MemoryCategory
    reason: str


@dataclass(frozen=True)
class AutoNoteResult:
    """Resultado da tentativa de gravação automática no vault."""

    saved: bool
    path: Path | None = None
    relative_path: str | None = None
    summary: str | None = None
    category: MemoryCategory | None = None
    decision: Decision | None = None
    notice: str | None = None


def auto_memory_enabled(environ: Mapping[str, str] | None = None) -> bool:
    """Lê YBY_AUTO_MEMORY (padrão: ligado). 0/false/no/off/nao desabilita."""

    source = environ if environ is not None else os.environ
    raw = source.get("YBY_AUTO_MEMORY", "1").strip().casefold()
    if not raw:
        return True
    return raw not in _DISABLED_VALUES


def detect_memorizable(prompt: str, reply_text: str) -> MemoryCandidate | None:
    """Heurística local e determinística para decidir se vale memorizar."""

    cleaned_prompt = _collapse_whitespace(prompt)
    cleaned_reply = _collapse_whitespace(reply_text)
    if not cleaned_prompt or not cleaned_reply:
        return None
    if _is_casual_prompt(cleaned_prompt):
        return None

    for category, pattern in _CATEGORY_PATTERNS:
        if pattern.search(cleaned_prompt):
            return MemoryCandidate(category=category, reason=f"sinal de {category} no pedido")
    for category, pattern in _CATEGORY_PATTERNS:
        if pattern.search(cleaned_reply):
            return MemoryCandidate(category=category, reason=f"sinal de {category} na resposta")
    return None


def classify_sensitivity(text: str) -> Decision:
    """Classifica sensibilidade com `Decision` de `src/safety` (D10) e sanitizador PII/segredos."""

    cleaned = text.strip()
    if not cleaned:
        return Decision("refuse", "conteúdo vazio")

    findings: set[str] = set()

    sanitized = sanitize_for_cloud(cleaned, environ={"YBY_CLOUD_SANITIZE": "1"})
    if sanitized.redactions > 0:
        findings.update(sanitized.by_type.keys())

    for label, pattern in _EXTRA_SENSITIVE_PATTERNS:
        if pattern.search(cleaned):
            findings.add(label)

    if _has_sensitive_file_reference(cleaned):
        findings.add("sensitive_file")

    if findings:
        labels = ", ".join(sorted(findings))
        return Decision("ask", f"conteúdo sensível detectado ({labels})")

    return Decision("run", "conteúdo seguro para memória")


def summarize_for_note(prompt: str, reply_text: str, category: MemoryCategory) -> str:
    """Gera resumo curto (1–2 frases) sem chamadas extras de LLM."""

    _ = category
    prompt_sentence = _first_sentence(prompt, max_chars=140)
    reply_sentence = _first_sentence(reply_text, max_chars=150)

    parts: list[str] = []
    if prompt_sentence:
        parts.append(prompt_sentence)

    if reply_sentence and not _is_trivial_ack(reply_sentence):
        if not parts or reply_sentence.casefold() != parts[0].casefold():
            parts.append(reply_sentence)

    summary = " ".join(parts[:2]).strip()
    if len(summary) > _MAX_SUMMARY_CHARS:
        summary = summary[: _MAX_SUMMARY_CHARS - 1].rstrip(" ,;:-") + "…"
    return summary


def format_note_markdown(
    summary: str,
    *,
    category: MemoryCategory,
    now: datetime | None = None,
) -> str:
    """Monta nota Markdown compatível com Obsidian."""

    stamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    iso_stamp = stamp.strftime("%Y-%m-%dT%H:%M:%SZ")
    return (
        "---\n"
        "source: yby-ask\n"
        f"category: {category}\n"
        f"created_at: {iso_stamp}\n"
        "---\n\n"
        f"{summary}\n"
    )


def maybe_save_auto_note(
    prompt: str,
    reply_text: str,
    *,
    enabled: bool = True,
    vault: Vault | None = None,
    environ: Mapping[str, str] | None = None,
    confirm_fn: Callable[[str], bool] | None = None,
    has_tty_fn: Callable[[], bool] | None = None,
    now: datetime | None = None,
) -> AutoNoteResult:
    """Avalia e grava nota automática no vault após a entrega da resposta."""

    if not enabled or not auto_memory_enabled(environ):
        return AutoNoteResult(saved=False)

    candidate = detect_memorizable(prompt, reply_text)
    if candidate is None:
        return AutoNoteResult(saved=False)

    summary = summarize_for_note(prompt, reply_text, candidate.category)
    if not summary:
        return AutoNoteResult(saved=False)

    target_vault = vault
    if target_vault is None:
        env_source = environ if environ is not None else os.environ
        vault_raw = env_source.get("YBY_VAULT_PATH", "").strip()
        if not vault_raw:
            return AutoNoteResult(saved=False)
        try:
            target_vault = Vault(Path(vault_raw)) if environ is not None else vault_from_env()
        except VaultError as exc:
            return AutoNoteResult(saved=False, notice=f"memória automática indisponível: {exc}")

    decision = classify_sensitivity(f"{prompt}\n{reply_text}\n{summary}")
    if decision.action == "refuse":
        return AutoNoteResult(saved=False, category=candidate.category, decision=decision)

    if decision.action == "ask":
        tty_check = (
            has_tty_fn
            if has_tty_fn is not None
            else (lambda: sys.stdin.isatty() and sys.stdout.isatty())
        )
        if not tty_check():
            return AutoNoteResult(
                saved=False,
                category=candidate.category,
                decision=decision,
                notice=(
                    f"nota não gravada: {decision.reason} "
                    "(sem confirmação interativa)."
                ),
            )
        if confirm_fn is None or not confirm_fn(
            f"Memória automática detectou {decision.reason}. Gravar nota no vault? [s/n]"
        ):
            return AutoNoteResult(
                saved=False,
                category=candidate.category,
                decision=decision,
                notice="nota não gravada (conteúdo sensível não confirmado).",
            )

    stamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    note_name = _unique_note_name(target_vault, candidate.category, summary, stamp)
    body = format_note_markdown(summary, category=candidate.category, now=stamp)

    try:
        saved_path = target_vault.write_note(note_name, body)
    except (VaultError, OSError) as exc:
        return AutoNoteResult(
            saved=False,
            category=candidate.category,
            decision=decision,
            notice=f"falha ao gravar nota automática: {exc}",
        )

    rel_path = saved_path.resolve().relative_to(target_vault.root.resolve()).as_posix()
    return AutoNoteResult(
        saved=True,
        path=saved_path,
        relative_path=rel_path,
        summary=summary,
        category=candidate.category,
        decision=decision,
        notice=f"nota gravada: {rel_path}",
    )


def _is_casual_prompt(cleaned_prompt: str) -> bool:
    normalized = cleaned_prompt.strip(" ?!.,;:\"'").casefold()
    if normalized in _CASUAL_EXACT:
        return True
    return any(pattern.search(cleaned_prompt) for pattern in _EPHEMERAL_PROMPT_PATTERNS)


def _has_sensitive_file_reference(text: str) -> bool:
    for raw_token in _TOKEN_SPLIT.findall(text):
        token = raw_token.lstrip(",:;!?").rstrip(".,:;!?").replace("\\", "/")
        if not token:
            continue
        # Exige formato de arquivo/caminho ou credencial para evitar falso positivo em texto comum.
        looks_like_file = (
            token.startswith(".")
            or "/" in token
            or "." in token
            or token.casefold().startswith(
                ("id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "credentials")
            )
        )
        if not looks_like_file:
            continue
        parts = tuple(part.casefold() for part in token.split("/") if part and part != ".")
        whole = "/".join(parts)
        for pattern in _SENSITIVE_FLOOR:
            wanted = pattern.casefold()
            if "/" in wanted:
                if fnmatchcase(whole, wanted):
                    return True
            elif any(fnmatchcase(part, wanted) for part in parts):
                return True
    return False


def _collapse_whitespace(text: str) -> str:
    return " ".join(text.split())


def _first_sentence(text: str, *, max_chars: int) -> str:
    cleaned = _collapse_whitespace(text)
    cleaned = re.sub(r"^(?:[#>*`-]+\s*)+", "", cleaned).strip()
    if not cleaned:
        return ""
    first = _SENTENCE_SPLIT.split(cleaned, maxsplit=1)[0].strip()
    if len(first) > max_chars:
        first = first[: max_chars - 1].rstrip(" ,;:-") + "…"
    elif first and first[-1] not in ".!?…":
        first = f"{first}."
    return first


def _is_trivial_ack(sentence: str) -> bool:
    stripped = _ACK_PREFIX.sub("", sentence).strip(" .!?")
    return not stripped or len(stripped) < 12


def _slugify(text: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text.casefold()).strip("-")
    if len(slug) > _MAX_SLUG_CHARS:
        slug = slug[:_MAX_SLUG_CHARS].rstrip("-")
    return slug or "nota"


def _unique_note_name(
    vault: Vault,
    category: MemoryCategory,
    summary: str,
    stamp: datetime,
) -> str:
    base = f"auto/{stamp.strftime('%Y-%m-%d_%H%M%S')}_{category}-{_slugify(summary)}"
    candidate = base
    counter = 2
    while (vault.root / f"{candidate}.md").exists():
        candidate = f"{base}_{counter}"
        counter += 1
    return candidate
