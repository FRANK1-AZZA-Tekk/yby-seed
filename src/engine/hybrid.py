"""Um único motor: Ollama por padrão; nuvem só quando o roteamento pede (D12)."""

from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from src.engine.budget import (
    CODE_BLOCKED_BUDGET,
    CODE_BLOCKED_LOCAL_ONLY,
    CODE_BLOCKED_NO_TTY,
    CloudBudget,
)
from src.engine.cache import ResponseCache
from src.engine.cloud_pricing import estimate_cost
from src.engine.cloud_usage_log import (
    EVENT_BLOCKED_AUTHZ,
    EVENT_BLOCKED_BUDGET,
    EVENT_BLOCKED_LOCAL_ONLY,
    EVENT_BLOCKED_NO_TTY,
    EVENT_CANCELLED,
    EVENT_COMPLETED,
    EVENT_CONFIRMED,
    EVENT_EXCEPTION_GRANTED,
    EVENT_FAILED,
    EVENT_REQUESTED,
    CloudUsageLog,
    utc_timestamp,
)
from src.engine.config import EngineConfig
from src.engine.context import trim_context
from src.engine.providers import (
    CascadingCloudProvider,
    CloudClient,
    CloudProvider,
    CloudResult,
    OllamaProvider,
    ProviderError,
    TextProvider,
)
from src.engine.routing import RouteDecision, decide_route
from src.security.cloud_authz import CODE_BLOCKED_AUTHZ, check_cloud_prompt
from src.security.cloud_sanitizer import SanitizeResult, sanitize_for_cloud
from src.yby_seed.ingress import resolve_fast_path
from src.yby_seed.security.scrubber import scrub_enabled, scrub_text

SYSTEM_PROMPT = (
    "Você é o YBY SEED, um exocórtex pessoal. "
    "Responda no idioma do pedido, de forma direta e útil. "
    "Não execute comandos, não acesse arquivos e não chame ferramentas."
)

LOCAL_CACHE_TAG = "local"
CLOUD_CACHE_PREFIX = "cloud"
DEFAULT_CLOUD_CONFIRM_TTL_SECONDS = 3600.0
CLOUD_CONFIRM_FILENAME = "cloud-confirm.json"

ProviderName = Literal["local", "cloud", "none"]


@dataclass(frozen=True)
class EngineReply:
    """Resposta pronta para o CLI imprimir."""

    text: str
    provider: ProviderName
    model: str
    reasons: tuple[str, ...]
    notice: str | None


def route_decision_from_config(
    config: EngineConfig,
    prompt: str,
    *,
    explicit_heavy: bool = False,
) -> RouteDecision:
    """Mesma decisão de rota que `HybridEngine.reply` usa antes de chamar provedores."""

    return decide_route(
        prompt,
        explicit_heavy=explicit_heavy,
        heavy_min_chars=config.heavy_min_chars,
        heavy_min_lines=config.heavy_min_lines,
        heavy_min_questions=config.heavy_min_questions,
        heavy_phrases=config.heavy_phrases,
    )


class HybridEngine:
    """Decide o destino e chama um provedor, com degradação explícita."""

    def __init__(
        self,
        config: EngineConfig,
        ollama: TextProvider,
        cloud: CloudClient,
        *,
        cache: ResponseCache | None = None,
        cloud_chain: CascadingCloudProvider | None = None,
        cloud_log: CloudUsageLog | None = None,
        budget: CloudBudget | None = None,
        confirm_fn: Callable[[str], bool] | None = None,
        has_tty_fn: Callable[[], bool] | None = None,
        cloud_confirm_path: Path | None = None,
        cloud_confirm_ttl_seconds: float = DEFAULT_CLOUD_CONFIRM_TTL_SECONDS,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.config = config
        self.ollama = ollama
        self.cloud = cloud
        self.cloud_chain = cloud_chain
        self.cache = cache or ResponseCache(ttl_seconds=config.cache_ttl_seconds)
        self.cloud_log = cloud_log or CloudUsageLog.from_env()
        self.budget = budget or CloudBudget.from_env()
        # Fail-closed: sem confirm_fn explícita, qualquer confirmação é negada
        # (alinhado a engine_from_env; CLI sempre injeta confirm_fn).
        if confirm_fn is None:
            self.confirm_fn = lambda _msg: False
        else:
            self.confirm_fn = confirm_fn
        self.has_tty_fn = has_tty_fn or (
            lambda: sys.stdin.isatty() and sys.stdout.isatty()
        )
        self._cloud_session_confirmed = False
        self._cloud_confirm_path = cloud_confirm_path
        self._cloud_confirm_ttl_seconds = max(float(cloud_confirm_ttl_seconds), 0.0)
        self._clock = clock or time.time
        self._budget_warn: str | None = None
        self._sanitize_notice: str | None = None

    def close(self) -> None:
        """Encerra sessões HTTP dos provedores (shutdown limpo)."""

        for candidate in (self.ollama, self.cloud, self.cloud_chain):
            if candidate is None:
                continue
            closer = getattr(candidate, "close", None)
            if callable(closer):
                closer()

    def reply(
        self,
        prompt: str,
        *,
        explicit_heavy: bool = False,
        explicit_local_fallback: bool = False,
    ) -> EngineReply:
        fast = resolve_fast_path(prompt)
        if fast is not None:
            return EngineReply(
                fast.output,
                "local",
                "fast_path",
                ("camada_zero",),
                None,
            )
        decision = route_decision_from_config(
            self.config,
            prompt,
            explicit_heavy=explicit_heavy,
        )
        if decision.target == "cloud":
            return self._cloud_first(
                prompt,
                decision,
                explicit_local_fallback=explicit_local_fallback,
            )
        return self._local_first(prompt, decision)

    def _local_first(self, prompt: str, decision: RouteDecision) -> EngineReply:
        cached = self._lookup_local(prompt)
        if cached is not None:
            return EngineReply(cached, "local", self.config.local_model, decision.reasons, None)
        try:
            text = self.ollama.complete(prompt, model=self.config.local_model, system=SYSTEM_PROMPT)
        except ProviderError as exc:
            return self._after_local_failure(decision, exc)
        self._store_local(prompt, text)
        return EngineReply(text, "local", self.config.local_model, decision.reasons, None)

    def _after_local_failure(
        self,
        decision: RouteDecision,
        local_error: ProviderError,
    ) -> EngineReply:
        """Falha Ollama no caminho local não dispara nuvem (D12 / fase P / #42)."""

        return EngineReply(
            "",
            "none",
            "",
            decision.reasons,
            (
                f"Ollama falhou ({local_error}). "
                "Nuvem não é acionada automaticamente após falha local (D12 / fase P). "
                "Use --heavy ou confirme nuvem quando o roteamento pedir capacidade extra."
            ),
        )

    def _cloud_first(
        self,
        prompt: str,
        decision: RouteDecision,
        *,
        explicit_local_fallback: bool = False,
    ) -> EngineReply:
        why = "; ".join(decision.reasons)
        self._budget_warn = None
        if self.budget.cloud_mode == "local_only":
            blocked = self._cloud_gate_reply(prompt, decision, purpose="route_cloud")
            reason = (
                blocked.notice
                if blocked is not None and blocked.notice
                else "YBY_CLOUD_MODE=local_only: nuvem desabilitada"
            )
            return self._local_after_cloud_block(
                prompt,
                decision,
                reason,
                explicit_local_fallback=explicit_local_fallback,
            )

        outbound, _stats = self._prepare_cloud_prompt(prompt)
        if not self.cloud.has_credentials():
            return self._local_without_cloud_key(
                prompt,
                decision,
                why,
                explicit_local_fallback=explicit_local_fallback,
            )

        # S1: gate (budget/TTY/confirm) antes do cache — hit de cache não contorna o teto.
        blocked = self._cloud_gate_reply(prompt, decision, purpose="route_cloud")
        if blocked is not None:
            # D12: teto/TTY/local_only não deve matar o ask se o Ollama responde.
            return self._local_after_cloud_block(
                prompt,
                decision,
                blocked.notice or "nuvem bloqueada",
                explicit_local_fallback=explicit_local_fallback,
            )

        cached = self._lookup_cloud(prompt, prepared_outbound=outbound)
        if cached is not None:
            return EngineReply(
                cached,
                "cloud",
                self.config.cloud_model,
                decision.reasons,
                self._compose_cloud_notice(),
            )

        try:
            result = self._cloud_call(
                prompt,
                purpose="route_cloud",
                prepared_outbound=outbound,
            )
        except ProviderError as cloud_error:
            return self._local_after_cloud_failure(
                prompt,
                decision,
                cloud_error,
                explicit_local_fallback=explicit_local_fallback,
            )
        return EngineReply(
            result.text,
            "cloud",
            result.model,
            decision.reasons,
            self._compose_cloud_notice(),
        )

    def _local_without_cloud_key(
        self,
        prompt: str,
        decision: RouteDecision,
        why: str,
        *,
        explicit_local_fallback: bool = False,
    ) -> EngineReply:
        prefix = (
            f"Pedido encaminhado à nuvem ({why}). YBY_CLOUD_API_KEY não está definida."
        )
        return self._reply_from_local(
            prompt,
            decision,
            prefix=prefix,
            failure_prefix=prefix,
            explicit_local_fallback=explicit_local_fallback,
        )

    def _local_after_cloud_failure(
        self,
        prompt: str,
        decision: RouteDecision,
        cloud_error: ProviderError,
        *,
        explicit_local_fallback: bool = False,
    ) -> EngineReply:
        prefix = f"Nuvem falhou ({cloud_error})."
        return self._reply_from_local(
            prompt,
            decision,
            prefix=prefix,
            failure_prefix=prefix,
            explicit_local_fallback=explicit_local_fallback,
        )

    def _local_after_cloud_block(
        self,
        prompt: str,
        decision: RouteDecision,
        reason: str,
        *,
        explicit_local_fallback: bool = False,
    ) -> EngineReply:
        clean = reason.strip().rstrip(".")
        prefix = f"Nuvem indisponível ({clean})."
        return self._reply_from_local(
            prompt,
            decision,
            prefix=prefix,
            failure_prefix=prefix,
            explicit_local_fallback=explicit_local_fallback,
        )

    def _reply_from_local(
        self,
        prompt: str,
        decision: RouteDecision,
        *,
        prefix: str,
        failure_prefix: str,
        explicit_local_fallback: bool = False,
    ) -> EngineReply:
        use_local_cache = decision.target == "local" or explicit_local_fallback
        if use_local_cache:
            cached = self._lookup_local(prompt)
            if cached is not None:
                return EngineReply(
                    cached,
                    "local",
                    self.config.local_model,
                    decision.reasons,
                    f"{prefix} Respondi com o cache local ({self.config.local_model}).",
                )
        try:
            text = self.ollama.complete(
                prompt, model=self.config.local_model, system=SYSTEM_PROMPT
            )
        except ProviderError as local_error:
            return EngineReply(
                "",
                "none",
                "",
                decision.reasons,
                f"{failure_prefix} Ollama também falhou ({local_error}).",
            )
        if use_local_cache:
            self._store_local(prompt, text)
        return EngineReply(
            text,
            "local",
            self.config.local_model,
            decision.reasons,
            f"{prefix} Respondi com o modelo local {self.config.local_model}.",
        )

    def _cloud_gate_reply(
        self,
        prompt: str,
        decision: RouteDecision,
        *,
        purpose: str,
        provider_label: str = "openrouter",
    ) -> EngineReply | None:
        model = self.config.cloud_model
        input_est = CloudUsageLog.estimate_tokens(prompt)
        self._budget_warn = None

        # §6.1 passo 3: authz vault antes de budget/confirm/HTTP.
        authz = check_cloud_prompt(prompt)
        if not authz.allowed:
            self.cloud_log.append(
                {
                    "timestamp": utc_timestamp(),
                    "provider": provider_label,
                    "model": model,
                    "purpose": purpose,
                    "input_tokens_estimate": input_est,
                    "output_tokens_estimate": 0,
                    "result": EVENT_BLOCKED_AUTHZ,
                }
            )
            return EngineReply("", "none", "", decision.reasons, authz.reason)

        evaluation = self.budget.evaluate(
            requires_confirmation=True,
            has_tty=self.has_tty_fn(),
        )

        if not evaluation.allowed:
            event = {
                "timestamp": utc_timestamp(),
                "provider": provider_label,
                "model": model,
                "purpose": purpose,
                "input_tokens_estimate": input_est,
                "output_tokens_estimate": 0,
                "result": _blocked_event(evaluation.code),
            }
            self.cloud_log.append(event)
            return EngineReply("", "none", "", decision.reasons, evaluation.reason)

        if evaluation.exception_granted:
            self.cloud_log.append(
                {
                    "timestamp": utc_timestamp(),
                    "provider": provider_label,
                    "model": model,
                    "purpose": purpose,
                    "input_tokens_estimate": input_est,
                    "output_tokens_estimate": 0,
                    "result": EVENT_EXCEPTION_GRANTED,
                    "meta": {"exception": True},
                }
            )
            self._budget_warn = evaluation.reason
        elif evaluation.reason.startswith("Aviso:"):
            self._budget_warn = evaluation.reason

        self.cloud_log.append(
            {
                "timestamp": utc_timestamp(),
                "provider": provider_label,
                "model": model,
                "purpose": purpose,
                "input_tokens_estimate": input_est,
                "output_tokens_estimate": 0,
                "result": EVENT_REQUESTED,
            }
        )

        est = estimate_cost(
            provider=provider_label,
            model=model,
            input_tokens=input_est,
            output_tokens=0,
        )
        needs_confirm = self.budget.should_confirm(
            input_tokens=input_est,
            estimated_cost_usd=est.usd,
            purpose=purpose,
            session_confirmed=self._has_valid_cloud_confirmation(),
            evaluation=evaluation,
        )
        if needs_confirm:
            if not self.has_tty_fn() and not self.budget.allow_no_tty:
                self.cloud_log.append(
                    {
                        "timestamp": utc_timestamp(),
                        "provider": provider_label,
                        "model": model,
                        "purpose": purpose,
                        "input_tokens_estimate": input_est,
                        "output_tokens_estimate": 0,
                        "result": EVENT_BLOCKED_NO_TTY,
                    }
                )
                return EngineReply(
                    "",
                    "none",
                    "",
                    decision.reasons,
                    "Confirmação de nuvem exige TTY (stdin/stdout interativo).",
                )
            cost_label = (
                f"~${est.usd:.4f}"
                if est.basis != "unknown_conservative"
                else f"tarifa desconhecida (teto local ~${est.usd:.4f})"
            )
            question = (
                f"Nuvem {provider_label}/{model} ({purpose}): "
                f"~{input_est} tokens in (estimados), {cost_label}. "
                f"Confirmar? [s/n] (SEED ≠ fatura do provedor)"
            )
            if not self.confirm_fn(question):
                self.cloud_log.append(
                    {
                        "timestamp": utc_timestamp(),
                        "provider": provider_label,
                        "model": model,
                        "purpose": purpose,
                        "input_tokens_estimate": input_est,
                        "output_tokens_estimate": 0,
                        "result": EVENT_CANCELLED,
                    }
                )
                return EngineReply(
                    "",
                    "none",
                    "",
                    decision.reasons,
                    "Uso de nuvem cancelado pelo usuário.",
                )
            self._persist_cloud_confirmation()
            self.cloud_log.append(
                {
                    "timestamp": utc_timestamp(),
                    "provider": provider_label,
                    "model": model,
                    "purpose": purpose,
                    "input_tokens_estimate": input_est,
                    "output_tokens_estimate": 0,
                    "result": EVENT_CONFIRMED,
                }
            )
        return None

    def _has_valid_cloud_confirmation(self) -> bool:
        if self._cloud_session_confirmed:
            return True
        if self._cloud_confirm_path is None or self._cloud_confirm_ttl_seconds <= 0:
            return False
        if not self._cloud_confirm_path.is_file():
            return False
        try:
            raw = json.loads(self._cloud_confirm_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            return False
        if not isinstance(raw, dict):
            return False
        confirmed_at = raw.get("confirmed_at")
        expires_at = raw.get("expires_at")
        if (
            isinstance(confirmed_at, bool)
            or not isinstance(confirmed_at, (int, float))
            or not math.isfinite(float(confirmed_at))
        ):
            return False
        now = float(self._clock())
        confirmed_ts = float(confirmed_at)
        if confirmed_ts > now + 60.0:
            return False
        if (
            isinstance(expires_at, (int, float))
            and not isinstance(expires_at, bool)
            and math.isfinite(float(expires_at))
        ):
            effective_expiry = min(
                float(expires_at),
                confirmed_ts + self._cloud_confirm_ttl_seconds,
            )
        else:
            effective_expiry = confirmed_ts + self._cloud_confirm_ttl_seconds
        if effective_expiry <= now:
            return False
        self._cloud_session_confirmed = True
        return True

    def _persist_cloud_confirmation(self) -> None:
        self._cloud_session_confirmed = True
        if self._cloud_confirm_path is None or self._cloud_confirm_ttl_seconds <= 0:
            return
        now = float(self._clock())
        payload = {
            "token": uuid.uuid4().hex,
            "confirmed_at": now,
            "expires_at": now + self._cloud_confirm_ttl_seconds,
        }
        tmp_path: Path | None = None
        try:
            self._cloud_confirm_path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(
                dir=str(self._cloud_confirm_path.parent),
                prefix=f".{self._cloud_confirm_path.name}.",
                suffix=".tmp",
            )
            tmp_path = Path(tmp_name)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(payload, ensure_ascii=False))
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass
            os.replace(tmp_path, self._cloud_confirm_path)
            try:
                os.chmod(self._cloud_confirm_path, 0o600)
            except OSError:
                pass
        except OSError:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)

    def _lookup(
        self,
        prompt: str,
        *,
        model: str,
        cache_extra: str = "",
    ) -> str | None:
        key = self.cache.make_key(
            prompt,
            model=model,
            system=SYSTEM_PROMPT,
            cache_extra=cache_extra,
        )
        return self.cache.get(key)

    def _lookup_local(self, prompt: str) -> str | None:
        return self._lookup(
            prompt,
            model=self.config.local_model,
            cache_extra=LOCAL_CACHE_TAG,
        )

    def _lookup_cloud(
        self,
        prompt: str,
        *,
        prepared_outbound: str | None = None,
    ) -> str | None:
        if prepared_outbound is None:
            outbound, _stats = self._prepare_cloud_prompt(prompt)
        else:
            outbound = prepared_outbound
        cached = self._lookup(
            outbound,
            model=self.config.cloud_model,
            cache_extra=self._cloud_cache_tag(),
        )
        if cached is not None:
            return cached
        legacy_tag = f"max_tokens={self.config.cloud_max_output_tokens}"
        return self._lookup(
            outbound,
            model=self.config.cloud_model,
            cache_extra=legacy_tag,
        )

    def _store(
        self,
        prompt: str,
        text: str,
        *,
        model: str,
        cache_extra: str = LOCAL_CACHE_TAG,
    ) -> None:
        key = self.cache.make_key(
            prompt,
            model=model,
            system=SYSTEM_PROMPT,
            cache_extra=cache_extra,
        )
        self.cache.set(key, text)

    def _store_local(self, prompt: str, text: str) -> None:
        self._store(
            prompt,
            text,
            model=self.config.local_model,
            cache_extra=LOCAL_CACHE_TAG,
        )

    @staticmethod
    def _cloud_cache_extra(max_output_tokens: int) -> str:
        return f"{CLOUD_CACHE_PREFIX}:max_tokens={max_output_tokens}"

    def _cloud_cache_tag(self) -> str:
        return self._cloud_cache_extra(self.config.cloud_max_output_tokens)

    def _prepare_cloud_prompt(self, prompt: str) -> tuple[str, SanitizeResult]:
        """Trim + sanitize antes de cache/HTTP (nunca enviar segredos/PII crus)."""

        trimmed = trim_context(prompt, self.config.cloud_max_chars)
        scrub_count = 0
        if scrub_enabled():
            scrubbed = scrub_text(trimmed)
            trimmed = scrubbed.sanitized_text
            scrub_count = scrubbed.total
        stats = sanitize_for_cloud(trimmed)
        redactions = stats.redactions + scrub_count
        if (stats.enabled and stats.redactions > 0) or scrub_count > 0:
            self._sanitize_notice = (
                f"Nuvem: {redactions} dado(s) sensível(is) redactado(s) no envio."
            )
        else:
            self._sanitize_notice = None
        return stats.text, stats

    def _compose_cloud_notice(self) -> str | None:
        parts = [p for p in (self._budget_warn, self._sanitize_notice) if p]
        if not parts:
            return None
        return " ".join(parts)

    def _cloud_call(
        self,
        prompt: str,
        *,
        purpose: str,
        prepared_outbound: str | None = None,
    ) -> CloudResult:
        # Authz defensivo antes de cache/HTTP (T10 / §6.1).
        authz = check_cloud_prompt(prompt)
        provider_label = "openrouter"
        cache_model = self.config.cloud_model
        if not authz.allowed:
            self.cloud_log.append(
                {
                    "timestamp": utc_timestamp(),
                    "provider": provider_label,
                    "model": cache_model,
                    "purpose": purpose,
                    "input_tokens_estimate": CloudUsageLog.estimate_tokens(prompt),
                    "output_tokens_estimate": 0,
                    "result": EVENT_BLOCKED_AUTHZ,
                }
            )
            raise ProviderError(authz.reason or "blocked_authz")

        if prepared_outbound is None:
            outbound, _stats = self._prepare_cloud_prompt(prompt)
        else:
            outbound = prepared_outbound
        key = self.cache.make_key(
            outbound,
            model=cache_model,
            system=SYSTEM_PROMPT,
            cache_extra=self._cloud_cache_tag(),
        )
        cached = None if prepared_outbound is not None else self.cache.get(key)
        input_est = CloudUsageLog.estimate_tokens(outbound)

        if cached is not None:
            return CloudResult(cached, cache_model, "cache")

        try:
            if self.cloud_chain is not None:
                result = self.cloud_chain.complete_with_meta(outbound, system=SYSTEM_PROMPT)
            else:
                detail_fn = getattr(self.cloud, "complete_detail", None)
                if callable(detail_fn):
                    detail = detail_fn(
                        outbound,
                        model=self.config.cloud_model,
                        system=SYSTEM_PROMPT,
                    )
                    result = CloudResult(
                        detail.text,
                        self.config.cloud_model,
                        "cloud",
                        input_tokens_reported=detail.input_tokens_reported,
                        output_tokens_reported=detail.output_tokens_reported,
                    )
                else:
                    text = self.cloud.complete(
                        outbound, model=self.config.cloud_model, system=SYSTEM_PROMPT
                    )
                    result = CloudResult(text, self.config.cloud_model, "cloud")
        except ProviderError as exc:
            self.cloud_log.append(
                {
                    "timestamp": utc_timestamp(),
                    "provider": provider_label,
                    "model": cache_model,
                    "purpose": purpose,
                    "input_tokens_estimate": input_est,
                    "output_tokens_estimate": 0,
                    "result": EVENT_FAILED,
                }
            )
            raise exc

        output_est = CloudUsageLog.estimate_tokens(result.text)
        cost = estimate_cost(
            provider=result.via,
            model=result.model,
            input_tokens=input_est,
            output_tokens=output_est,
        )
        self.cloud_log.append(
            _cloud_completed_event(
                provider=result.via,
                model=result.model,
                purpose=purpose,
                input_est=input_est,
                output_est=output_est,
                estimated_cost_usd=cost.usd,
                cost_basis=cost.basis,
                result=result,
            )
        )
        self.cache.set(key, result.text)
        return result


def _cloud_completed_event(
    *,
    provider: str,
    model: str,
    purpose: str,
    input_est: int,
    output_est: int,
    estimated_cost_usd: float,
    result: CloudResult,
    cost_basis: str | None = None,
) -> dict[str, object]:
    """Monta cloud_completed com estimativas obrigatórias e tokens reportados opcionais."""

    event: dict[str, object] = {
        "timestamp": utc_timestamp(),
        "provider": provider,
        "model": model,
        "purpose": purpose,
        "input_tokens_estimate": input_est,
        "output_tokens_estimate": output_est,
        "estimated_cost_usd": estimated_cost_usd,
        "result": EVENT_COMPLETED,
    }
    if cost_basis is not None:
        event["meta"] = {
            "token_basis": "estimated",
            "cost_basis": cost_basis,
        }
    if result.input_tokens_reported is not None:
        event["input_tokens_reported"] = result.input_tokens_reported
    if result.output_tokens_reported is not None:
        event["output_tokens_reported"] = result.output_tokens_reported
    return event


def _blocked_event(code: str) -> str:
    if code == CODE_BLOCKED_LOCAL_ONLY:
        return EVENT_BLOCKED_LOCAL_ONLY
    if code == CODE_BLOCKED_BUDGET:
        return EVENT_BLOCKED_BUDGET
    if code == CODE_BLOCKED_NO_TTY:
        return EVENT_BLOCKED_NO_TTY
    if code == CODE_BLOCKED_AUTHZ:
        return EVENT_BLOCKED_AUTHZ
    return EVENT_BLOCKED_BUDGET


def _default_state_dir(
    *,
    environ: Mapping[str, str] | None = None,
    platform: str | None = None,
) -> Path:
    """Diretório de estado multi-plataforma (POSIX XDG / Windows AppData\\Local)."""

    env = os.environ if environ is None else environ
    plat = sys.platform if platform is None else platform
    if plat.startswith("win") or plat == "cygwin":
        local_app_data = env.get("LOCALAPPDATA", "").strip()
        if local_app_data:
            return Path(local_app_data) / "yby-seed"
        return Path.home() / "AppData" / "Local" / "yby-seed"
    xdg_state = env.get("XDG_STATE_HOME", "").strip()
    if xdg_state:
        return Path(xdg_state).expanduser() / "yby-seed"
    return Path.home() / ".local" / "state" / "yby-seed"


def _cloud_confirm_ttl_seconds(environ: Mapping[str, str] | None = None) -> float:
    env = os.environ if environ is None else environ
    raw = env.get("YBY_CLOUD_CONFIRM_TTL_SECONDS", "").strip()
    if not raw:
        return DEFAULT_CLOUD_CONFIRM_TTL_SECONDS
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_CLOUD_CONFIRM_TTL_SECONDS
    if not math.isfinite(value) or value <= 0:
        return 0.0
    return value


def _cloud_confirm_path(
    environ: Mapping[str, str] | None = None,
    *,
    platform: str | None = None,
) -> Path | None:
    env = os.environ if environ is None else environ
    raw = env.get("YBY_CLOUD_CONFIRM_PATH", "").strip()
    if raw.casefold() in {"memory", "off", "0", "-"}:
        return None
    try:
        path = (
            Path(raw).expanduser()
            if raw
            else _default_state_dir(environ=env, platform=platform)
            / CLOUD_CONFIRM_FILENAME
        )
        path.parent.mkdir(parents=True, exist_ok=True)
    except (OSError, RuntimeError):
        return None
    return path


def _response_cache(
    config: EngineConfig,
    *,
    environ: Mapping[str, str] | None = None,
    platform: str | None = None,
) -> ResponseCache:
    """Cache em memória, ou em disco para o CLI que sai a cada pedido."""

    ttl = config.cache_ttl_seconds
    if ttl <= 0:
        return ResponseCache(ttl_seconds=ttl)
    env = os.environ if environ is None else environ
    raw = env.get("YBY_CACHE_PATH", "").strip()
    if raw.casefold() in {"memory", "off", "0", "-"}:
        return ResponseCache(ttl_seconds=ttl)
    try:
        path = (
            Path(raw).expanduser()
            if raw
            else _default_state_dir(environ=env, platform=platform)
            / "response-cache.json"
        )
        path.parent.mkdir(parents=True, exist_ok=True)
    except (OSError, RuntimeError):
        return ResponseCache(ttl_seconds=ttl)
    return ResponseCache(ttl_seconds=ttl, path=path)


def engine_from_env(
    *,
    confirm_fn: Callable[[str], bool] | None = None,
    has_tty_fn: Callable[[], bool] | None = None,
    cloud_log: CloudUsageLog | None = None,
    budget: CloudBudget | None = None,
) -> HybridEngine:
    """Monta o motor com os clientes HTTP reais e a configuração do ambiente."""

    config = EngineConfig.from_env()
    primary = CloudProvider(
        config.cloud_base_url,
        api_key=config.cloud_api_key,
        timeout=config.cloud_timeout,
        max_output_tokens=config.cloud_max_output_tokens,
    )
    fallback = CloudProvider(
        config.cloud_fallback_base_url,
        api_key=config.cloud_fallback_api_key,
        timeout=config.cloud_timeout,
        max_output_tokens=config.cloud_max_output_tokens,
    )
    chain = CascadingCloudProvider(
        primary,
        primary_model=config.cloud_model,
        primary_label="openrouter",
        fallback=fallback,
        fallback_model=config.cloud_fallback_model,
        fallback_label="grok",
    )
    effective_confirm = confirm_fn if confirm_fn is not None else (lambda _msg: False)
    effective_tty = (
        has_tty_fn
        if has_tty_fn is not None
        else (lambda: sys.stdin.isatty() and sys.stdout.isatty())
    )
    return HybridEngine(
        config,
        ollama=OllamaProvider(config.ollama_base_url, timeout=config.ollama_timeout),
        cloud=chain,
        cloud_chain=chain,
        cache=_response_cache(config),
        cloud_log=cloud_log,
        budget=budget,
        confirm_fn=effective_confirm,
        has_tty_fn=effective_tty,
        cloud_confirm_path=_cloud_confirm_path(),
        cloud_confirm_ttl_seconds=_cloud_confirm_ttl_seconds(),
    )
