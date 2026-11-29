"""Memória automática local para o comando `ask` (heurística + LLM local + D10)."""

from __future__ import annotations

import json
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

import requests

from src.engine.config import DEFAULT_LOCAL_MODEL, DEFAULT_OLLAMA_BASE_URL
from src.engine.providers import ProviderError, _ollama_text, build_ollama_generate_payload
from src.memory.semantic import is_loopback_url
from src.memory.vault import Vault, VaultError, vault_from_env
from src.safety.policy import _SENSITIVE_FLOOR, Decision
from src.security.cloud_sanitizer import sanitize_for_cloud

MemoryCategory = Literal["lembrete", "decisao", "preferencia", "fato", "action", "summary"]
LLMClassificationKind = Literal["fato", "action", "summary", "nada"]

VOICE_SAVED_CONFIRMATION = "Nota gravada na memória."
LLM_CLASSIFIER_TIMEOUT_SECONDS = 5.0
_LLM_CLASSIFIER_NUM_PREDICT = 160
_LLM_INPUT_MAX_CHARS = 600
_VALID_LLM_TYPES = frozenset({"fato", "action", "summary", "nada"})

LLM_CLASSIFIER_SYSTEM_PROMPT = (
    "Você classifica conversas do YBY SEED para memória pessoal de longo prazo. "
    "Responda APENAS com um objeto JSON válido no formato "
    '{"tipo": "fato|action|summary|nada", "resumo": "..."}. '
    "Use 'fato' para preferência, hardware ou ambiente durável do usuário; "
    "'action' para tarefa, compra ou compromisso futuro específico a cumprir; "
    "'summary' para decisão, arquitetura ou alinhamento de projeto; "
    "e 'nada' para saudação, estado passageiro ('estou com fome/sono') ou dúvida genérica. "
    "Quando 'tipo' for diferente de 'nada', escreva 'resumo' em 1-2 frases curtas em português."
)

LLM_CLASSIFIER_FEW_SHOT_PROMPT = (
    "Exemplos rotulados:\n"
    '1) Pedido: "Atualmente uso Arch Linux no notebook e Debian no PC de casa."\n'
    '   Resposta: "Boa combinação para desenvolvimento e servidor local."\n'
    '   JSON: {"tipo": "fato", "resumo": "O usuário utiliza Arch Linux no notebook '
    'e Debian no PC de casa."}\n\n'
    '2) Pedido: "Meu monitor secundário fica na vertical para ler logs e código."\n'
    '   Resposta: "Ajuda bastante a acompanhar arquivos longos."\n'
    '   JSON: {"tipo": "fato", "resumo": "O usuário usa um monitor secundário na vertical '
    'para leitura de logs e código."}\n\n'
    '3) Pedido: "Preciso enviar o relatório financeiro para o cliente na terça antes das 18h."\n'
    '   Resposta: "Organize os números ainda na segunda para revisar com calma."\n'
    '   JSON: {"tipo": "action", "resumo": "Enviar o relatório financeiro para o cliente '
    'na terça-feira antes das 18h."}\n\n'
    '4) Pedido: "Mantivemos o Whisper em CPU para liberar a GTX 1650 para o modelo local."\n'
    '   Resposta: "Assim os 4 GB de VRAM ficam dedicados ao qwen2.5-coder:3b."\n'
    '   JSON: {"tipo": "summary", "resumo": "Pipeline de voz com Whisper em CPU para '
    'reservar a VRAM da GTX 1650 ao modelo local."}\n\n'
    '5) Pedido: "Alinhamos entregas quinzenais no projeto com foco em testes e estabilidade."\n'
    '   Resposta: "Boa cadência para manter previsibilidade."\n'
    '   JSON: {"tipo": "summary", "resumo": "Entregas quinzenais alinhadas no projeto '
    'com foco em testes e estabilidade."}\n\n'
    '6) Pedido: "Que horas são agora?"\n'
    '   Resposta: "Não tenho acesso ao relógio do sistema."\n'
    '   JSON: {"tipo": "nada", "resumo": ""}\n\n'
    '7) Pedido: "Qual a diferença entre lista e tupla em Python?"\n'
    '   Resposta: "Listas são mutáveis e tuplas são imutáveis."\n'
    '   JSON: {"tipo": "nada", "resumo": ""}\n\n'
    '8) Pedido: "Estou com sono hoje depois do almoço."\n'
    '   Resposta: "Uma pausa curta ou um café pode ajudar."\n'
    '   JSON: {"tipo": "nada", "resumo": ""}\n\n'
    "Classifique a conversa abaixo e devolva somente o JSON:\n"
)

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

_SIMPLE_LOOKUP_PREFIX = re.compile(
    r"^(?:"
    r"explic[ae]|o\s+que\s+[ée]|como\s+(?:funciona|fazer|usar)|"
    r"qual\s+(?:[ée]\s+)?(?:a\s+diferen[çc]a|o\s+significado)|"
    r"quanto\s+[ée]|defin[ae]|resuma\s+o\s+que\s+[ée]|traduza"
    r")\b",
    re.IGNORECASE,
)

_PERSONAL_OR_CONTEXT_HINT = re.compile(
    r"\b(?:"
    r"eu|meu|minha|meus|minhas|nosso|nossa|"
    r"vamos|preciso|tenho|amanh[ãa]|semana|reuni[ãa]o|entrega|prazo|projeto|equipe|cliente|servidor|hub"
    r")\b",
    re.IGNORECASE,
)

_TASK_ACTION_VERBS = (
    r"lembrar|fazer\s+tod[oa]|entregar|pagar|revisar|comprar|enviar|agendar|"
    r"atualizar|trocar|configurar|consertar|marcar|ligar|resolver|corrigir|"
    r"instalar|testar|finalizar|concluir"
)

_SCHEDULED_DAY_PREFIX = (
    r"(?:amanh[ãa]|hoje\s+[àa]\s+noite|"
    r"na\s+(?:segunda|ter[çc]a|quarta|quinta|sexta)(?:-feira)?|"
    r"no\s+(?:s[áa]bado|domingo)|semana\s+que\s+vem|pr[óo]xima\s+semana)"
)

_CATEGORY_PATTERNS: tuple[tuple[MemoryCategory, re.Pattern[str]], ...] = (
    (
        "lembrete",
        re.compile(
            r"\b(?:"
            r"lembre[\s-]?me|me\s+lembr[ae]|lembr[ae]\s+(?:de|que)|"
            r"n[ãa]o\s+esquec\w*|"
            r"anot[ae]\s+(?:que|a[íi]|isso)|"
            r"guard[ae]\s+(?:que|isso|na\s+mem[óo]ria)|"
            r"memoriz[ae]|"
            r"registr[ae]\s+(?:que|isso)|"
            rf"(?:preciso|tenho\s+que)\s+(?:{_TASK_ACTION_VERBS})|"
            rf"{_SCHEDULED_DAY_PREFIX}\s+(?:eu\s+)?vou\s+(?:{_TASK_ACTION_VERBS})|"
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
        "summary",
        re.compile(
            r"\b(?:"
            r"estou\s+(?:desenvolvendo|construindo|criando|mantendo)\s+(?:o|a|um|uma)\s+\S+"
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
            r"(?:^(?:atualmente\s+|normalmente\s+|hoje\s+)?(?:eu\s+)?(?:uso|utilizo)\s+[^?!]{2,50}"
            r"\b(?:no\s+(?:pc|notebook|desktop|servidor|hub|trabalho|dia\s+a\s+dia)|"
            r"em\s+casa|como\s+(?:editor|sistema|navegador|terminal))\b)|"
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
_CODE_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


class AutoNoteClassifierError(RuntimeError):
    """Falha no classificador LLM local (rede, timeout ou JSON inválido)."""


@dataclass(frozen=True)
class MemoryCandidate:
    """Conteúdo classificado como memorizável."""

    category: MemoryCategory
    reason: str


@dataclass(frozen=True)
class LLMClassification:
    """Resultado validado do classificador LLM local."""

    tipo: LLMClassificationKind
    resumo: str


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
    """Heurística local rápida e determinística para decidir se vale memorizar."""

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


def parse_llm_classification(raw_text: str) -> LLMClassification:
    """Valida manualmente o JSON estruturado devolvido pelo LLM local."""

    cleaned = _CODE_FENCE.sub("", raw_text.strip()).strip()
    if not cleaned:
        raise AutoNoteClassifierError("classificador local devolveu resposta vazia")
    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise AutoNoteClassifierError(f"JSON inválido do classificador local: {exc.msg}") from exc
    if not isinstance(payload, dict):
        raise AutoNoteClassifierError("classificador local não devolveu um objeto JSON")

    raw_tipo = payload.get("tipo")
    if not isinstance(raw_tipo, str):
        raise AutoNoteClassifierError("campo 'tipo' ausente ou inválido no JSON")
    tipo = raw_tipo.strip().casefold()
    if tipo not in _VALID_LLM_TYPES:
        raise AutoNoteClassifierError(f"valor inválido para 'tipo': {raw_tipo!r}")

    raw_resumo = payload.get("resumo", "")
    if not isinstance(raw_resumo, str):
        raise AutoNoteClassifierError("campo 'resumo' deve ser string")
    resumo = _normalize_summary_text(raw_resumo)

    if tipo == "nada":
        return LLMClassification(tipo="nada", resumo="")
    if not resumo:
        raise AutoNoteClassifierError(f"campo 'resumo' vazio para tipo '{tipo}'")
    return LLMClassification(tipo=tipo, resumo=resumo)  # type: ignore[arg-type]


def classify_with_local_llm(
    prompt: str,
    reply_text: str,
    *,
    environ: Mapping[str, str] | None = None,
    base_url: str | None = None,
    model: str | None = None,
    timeout: float = LLM_CLASSIFIER_TIMEOUT_SECONDS,
    complete_fn: Callable[[str, str, str], str] | None = None,
) -> LLMClassification:
    """Classifica casos ambíguos no Ollama local (qwen2.5-coder:3b, sem nuvem)."""

    env_source = environ if environ is not None else os.environ
    effective_base = (
        base_url
        or env_source.get("YBY_OLLAMA_BASE_URL", "").strip()
        or DEFAULT_OLLAMA_BASE_URL
    )
    effective_model = (
        model
        or env_source.get("YBY_LOCAL_MODEL", "").strip()
        or DEFAULT_LOCAL_MODEL
    )
    user_prompt = (
        f"{LLM_CLASSIFIER_FEW_SHOT_PROMPT}"
        f'Pedido: "{_truncate_for_classifier(prompt)}"\n'
        f'Resposta: "{_truncate_for_classifier(reply_text)}"\n'
        "JSON:"
    )

    if complete_fn is not None:
        raw = complete_fn(user_prompt, effective_model, LLM_CLASSIFIER_SYSTEM_PROMPT)
    else:
        raw = _complete_local_ollama(
            user_prompt,
            base_url=effective_base,
            model=effective_model,
            system=LLM_CLASSIFIER_SYSTEM_PROMPT,
            timeout=timeout,
        )
    return parse_llm_classification(raw)


def _complete_local_ollama(
    prompt: str,
    *,
    base_url: str,
    model: str,
    system: str,
    timeout: float,
) -> str:
    """Chamada única ao Ollama local respeitando teto de latência (sem retry longo)."""

    if not is_loopback_url(base_url):
        raise AutoNoteClassifierError(
            f"YBY_OLLAMA_BASE_URL fora do loopback não permitido (D3/D12): {base_url}"
        )

    url = f"{base_url.rstrip('/')}/api/generate"
    payload = build_ollama_generate_payload(
        prompt,
        model=model,
        system=system,
        ollama_format="json",
    )
    options = dict(payload.get("options", {}))
    options["num_predict"] = _LLM_CLASSIFIER_NUM_PREDICT
    options["temperature"] = 0
    payload["options"] = options

    connect_timeout = min(2.0, timeout)
    try:
        response = requests.post(url, json=payload, timeout=(connect_timeout, timeout))
    except requests.RequestException as exc:
        raise AutoNoteClassifierError(f"Ollama indisponível em {url}: {exc}") from exc

    if response.status_code >= 400:
        raise AutoNoteClassifierError(f"Ollama respondeu HTTP {response.status_code} em {url}")

    try:
        body = response.json()
    except ValueError as exc:
        raise AutoNoteClassifierError("Ollama devolveu corpo que não é JSON") from exc
    if not isinstance(body, dict):
        raise AutoNoteClassifierError("Ollama devolveu JSON que não é um objeto")

    try:
        return _ollama_text(body, model)
    except ProviderError as exc:
        raise AutoNoteClassifierError(str(exc)) from exc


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
    llm_classifier: Callable[[str, str], LLMClassification] | None = None,
    error_fn: Callable[[str], None] | None = None,
    now: datetime | None = None,
) -> AutoNoteResult:
    """Avalia (heurística rápida + LLM local em ambíguos) e grava nota no vault."""

    if not enabled or not auto_memory_enabled(environ):
        return AutoNoteResult(saved=False)

    cleaned_prompt = _collapse_whitespace(prompt)
    cleaned_reply = _collapse_whitespace(reply_text)
    if not cleaned_prompt or not cleaned_reply:
        return AutoNoteResult(saved=False)
    if _is_casual_prompt(cleaned_prompt):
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

    candidate = detect_memorizable(prompt, reply_text)
    category: MemoryCategory
    summary: str

    if candidate is not None:
        category = candidate.category
        summary = summarize_for_note(prompt, reply_text, category)
    else:
        if _is_simple_lookup_or_trivial(cleaned_prompt, cleaned_reply):
            return AutoNoteResult(saved=False)
        log_err = error_fn if error_fn is not None else (lambda msg: print(msg, file=sys.stderr))
        try:
            classification = (
                llm_classifier(prompt, reply_text)
                if llm_classifier is not None
                else classify_with_local_llm(prompt, reply_text, environ=environ)
            )
        except (
            AutoNoteClassifierError,
            ProviderError,
            requests.RequestException,
            TimeoutError,
            OSError,
        ) as exc:
            log_err(f"memória automática: falha no classificador local ({exc}); usando heurística.")
            return AutoNoteResult(saved=False)

        if classification.tipo == "nada":
            return AutoNoteResult(saved=False)
        category = classification.tipo
        summary = classification.resumo

    if not summary:
        return AutoNoteResult(saved=False)

    decision = classify_sensitivity(f"{prompt}\n{reply_text}\n{summary}")
    if decision.action == "refuse":
        return AutoNoteResult(saved=False, category=category, decision=decision)

    if decision.action == "ask":
        tty_check = (
            has_tty_fn
            if has_tty_fn is not None
            else (lambda: sys.stdin.isatty() and sys.stdout.isatty())
        )
        if not tty_check():
            return AutoNoteResult(
                saved=False,
                category=category,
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
                category=category,
                decision=decision,
                notice="nota não gravada (conteúdo sensível não confirmado).",
            )

    stamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    note_name = _unique_note_name(target_vault, category, summary, stamp)
    body = format_note_markdown(summary, category=category, now=stamp)

    try:
        saved_path = target_vault.write_note(note_name, body)
    except (VaultError, OSError) as exc:
        return AutoNoteResult(
            saved=False,
            category=category,
            decision=decision,
            notice=f"falha ao gravar nota automática: {exc}",
        )

    rel_path = saved_path.resolve().relative_to(target_vault.root.resolve()).as_posix()
    return AutoNoteResult(
        saved=True,
        path=saved_path,
        relative_path=rel_path,
        summary=summary,
        category=category,
        decision=decision,
        notice=f"nota gravada: {rel_path}",
    )


def _is_casual_prompt(cleaned_prompt: str) -> bool:
    normalized = cleaned_prompt.strip(" ?!.,;:\"'").casefold()
    if normalized in _CASUAL_EXACT:
        return True
    return any(pattern.search(cleaned_prompt) for pattern in _EPHEMERAL_PROMPT_PATTERNS)


def _is_simple_lookup_or_trivial(cleaned_prompt: str, cleaned_reply: str) -> bool:
    """Rejeição rápida de consultas genéricas simples sem acionar LLM."""

    has_personal_hint = bool(_PERSONAL_OR_CONTEXT_HINT.search(cleaned_prompt))
    if (
        _SIMPLE_LOOKUP_PREFIX.search(cleaned_prompt)
        and not has_personal_hint
        and len(cleaned_prompt) < 120
        and len(cleaned_reply) < 220
    ):
        return True
    if (
        len(cleaned_prompt.split()) <= 3
        and len(cleaned_reply.split()) <= 8
        and not has_personal_hint
    ):
        return True
    return False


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


def _truncate_for_classifier(text: str) -> str:
    cleaned = _collapse_whitespace(text)
    if len(cleaned) <= _LLM_INPUT_MAX_CHARS:
        return cleaned
    return cleaned[: _LLM_INPUT_MAX_CHARS - 1].rstrip() + "…"


def _normalize_summary_text(text: str) -> str:
    cleaned = _collapse_whitespace(text)
    cleaned = re.sub(r"^(?:[#>*`-]+\s*)+", "", cleaned).strip()
    if not cleaned:
        return ""
    sentences = _SENTENCE_SPLIT.split(cleaned, maxsplit=2)[:2]
    joined = " ".join(part.strip() for part in sentences if part.strip())
    if len(joined) > _MAX_SUMMARY_CHARS:
        joined = joined[: _MAX_SUMMARY_CHARS - 1].rstrip(" ,;:-") + "…"
    return joined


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
