"""Serviço do Agent Feed: cards vivos, workers em background e HITL 1-toque."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import sqlite3
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from src.yby.audio.mqtt_bus import InMemoryMqttBus, MqttPublisher
from src.yby.extensions.intent_control import IntentControlError, SystemIntentController
from src.yby.feed.schemas import (
    FEED_PROPOSE_MAX_BYTES,
    FeedEventIn,
    FeedItem,
    FeedItemCreate,
    FeedProposeDepthError,
    FeedProposeIn,
    find_forbidden_feed_keys,
)
from src.yby.feed.store import FeedStore
from src.yby.feed.views import compact_card_json

FEED_MQTT_PREFIX = "yby/feed"
FEED_MQTT_CARD_PREFIX = f"{FEED_MQTT_PREFIX}/card"
FEED_MQTT_PENDING_TOPIC = f"{FEED_MQTT_PREFIX}/pending"
FEED_MQTT_PROPOSE_PREFIX = f"{FEED_MQTT_PREFIX}/propose"
_CARD_TOPIC_RE = re.compile(rf"^{re.escape(FEED_MQTT_CARD_PREFIX)}/[A-Za-z0-9_-]+$")
_PROPOSE_TOPIC_RE = re.compile(
    rf"^{re.escape(FEED_MQTT_PROPOSE_PREFIX)}/([a-z0-9][a-z0-9-]{{0,31}})$"
)
_PENDING_STATUSES = frozenset({"pending", "awaiting_approval"})
_VALID_SOURCE_NODES: frozenset[str] = frozenset(
    {
        "pc-hub",
        "xiaomi-12",
        "cybertupa",
        "twatch-s3",
        "yby-glass",
        "moto-edge-30",
        "system",
    }
)
ActionHandler = Callable[[FeedItem], Awaitable[dict[str, Any]]]

# Decisão do servidor — cliente NÃO controla requires_approval.
# system_intent nunca entra aqui (HITL sempre obrigatório).
ACTIONS_WITHOUT_APPROVAL: frozenset[str] = frozenset({"noop"})

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def is_allowed_feed_publish_topic(topic: str) -> bool:
    """Allowlist fechada de tópicos de *saída* do Feed."""

    if topic == FEED_MQTT_PENDING_TOPIC:
        return True
    return _CARD_TOPIC_RE.fullmatch(topic) is not None


class FeedServiceError(RuntimeError):
    def __init__(self, detail: str, *, status_code: int = 400) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def _action_name(payload: dict[str, Any]) -> str:
    return str(payload.get("action") or "noop")


def _validate_client_approval_flags(payload: dict[str, Any]) -> None:
    """Rejeita tentativa do cliente de dispensar HITL em system_intent."""

    action = _action_name(payload)
    if action != "system_intent":
        return
    if "requires_approval" in payload and payload.get("requires_approval") is False:
        raise FeedServiceError(
            "system_intent exige aprovação humana; requires_approval=false rejeitado",
            status_code=422,
        )


def _server_requires_approval(payload: dict[str, Any]) -> bool:
    action = _action_name(payload)
    return action not in ACTIONS_WITHOUT_APPROVAL


class FeedService:
    """Orquestra persistência, MQTT `yby/feed/#` e execução em background."""

    def __init__(
        self,
        *,
        store: FeedStore | None = None,
        db_path: Path | None = None,
        mqtt_bus: MqttPublisher | None = None,
        intent: SystemIntentController | None = None,
        action_handlers: dict[str, ActionHandler] | None = None,
        propose_rate_limit: int = 30,
        propose_global_rate_limit: int = 120,
        propose_rate_window_s: float = 60.0,
        propose_max_bytes: int = FEED_PROPOSE_MAX_BYTES,
        propose_max_pending: int = 200,
        propose_max_pending_per_node: int = 50,
    ) -> None:
        if store is not None:
            self.store = store
        else:
            path = db_path or Path("logs/yby_feed.sqlite3")
            self.store = FeedStore(path)
        self.mqtt_bus: MqttPublisher = mqtt_bus or InMemoryMqttBus()
        self.intent = intent or SystemIntentController()
        self._handlers: dict[str, ActionHandler] = action_handlers or {}
        self._subscribers: list[asyncio.Queue[FeedItem]] = []
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        self.propose_rate_limit = max(1, propose_rate_limit)
        self.propose_global_rate_limit = max(1, propose_global_rate_limit)
        self.propose_rate_window_s = max(0.1, propose_rate_window_s)
        self.propose_max_bytes = max(64, propose_max_bytes)
        self.propose_max_pending = max(1, propose_max_pending)
        per_node = max(1, propose_max_pending_per_node)
        if per_node > self.propose_max_pending:
            raise ValueError(
                "propose_max_pending_per_node deve ser <= propose_max_pending"
            )
        self.propose_max_pending_per_node = per_node
        self._propose_hits: dict[str, list[float]] = {}
        self._propose_global_hits: list[float] = []
        self._register_default_handlers()

    def _register_default_handlers(self) -> None:
        if "system_intent" not in self._handlers:
            self._handlers["system_intent"] = self._handle_system_intent
        if "noop" not in self._handlers:
            self._handlers["noop"] = self._handle_noop

    async def ensure_ready(self) -> None:
        await self.store.ensure_schema()

    def subscribe(self) -> asyncio.Queue[FeedItem]:
        queue: asyncio.Queue[FeedItem] = asyncio.Queue(maxsize=256)
        self._subscribers.append(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[FeedItem]) -> None:
        if queue in self._subscribers:
            self._subscribers.remove(queue)

    async def _broadcast(self, item: FeedItem) -> None:
        dead: list[asyncio.Queue[FeedItem]] = []
        for queue in self._subscribers:
            try:
                queue.put_nowait(item)
            except asyncio.QueueFull:
                dead.append(queue)
        for queue in dead:
            self.unsubscribe(queue)

    async def _safe_publish(self, topic: str, payload: str) -> None:
        if not is_allowed_feed_publish_topic(topic):
            logger.warning("tópico MQTT fora da allowlist ignorado: %s", topic)
            return
        try:
            await self.mqtt_bus.publish(topic, payload, qos=1)
        except Exception as exc:  # noqa: BLE001 — falha de broker não quebra a API
            logger.warning("MQTT feed publish falhou (%s): %s", topic, exc)

    async def _publish_pending_summary(self) -> None:
        items, total = await self.list_items(limit=50)
        pending_ids = [it.id for it in items if it.status in _PENDING_STATUSES]
        payload = json.dumps(
            {"count": len(pending_ids), "ids": pending_ids, "listed_total": total},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        await self._safe_publish(FEED_MQTT_PENDING_TOPIC, payload)

    async def _publish_mqtt(self, item: FeedItem) -> None:
        """Projeção compacta em `yby/feed/card/<id>` + resumo de pendentes."""

        topic = f"{FEED_MQTT_CARD_PREFIX}/{item.id}"
        await self._safe_publish(topic, compact_card_json(item))
        await self._publish_pending_summary()

    async def create_item(self, body: FeedItemCreate) -> FeedItem:
        payload = dict(body.action_payload or {})
        _validate_client_approval_flags(payload)
        item = FeedItem(
            source_node=body.source_node,
            category=body.category,
            summary=body.summary,
            action_payload=payload,
            status=body.status,
            topic=body.topic,
            timestamp=_utc_now(),
            idempotency_key=body.idempotency_key,
        )
        await self.store.insert(item)
        await self._publish_mqtt(item)
        await self._broadcast(item)
        if item.category == "background_task" and item.status in {"pending", "running"}:
            self.spawn_background(item.id)
        return item

    async def ingest_event(self, event: FeedEventIn) -> FeedItem:
        return await self.create_item(
            FeedItemCreate(
                source_node=event.source_node,
                category=event.category,
                summary=event.summary,
                action_payload=event.action_payload,
                status=event.status,
                topic=event.topic,
            )
        )

    async def ingest_mqtt_payload(self, topic: str, payload: str | bytes) -> FeedItem:
        raw = payload.decode("utf-8") if isinstance(payload, bytes) else payload
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise FeedServiceError("payload MQTT do feed deve ser objeto JSON")
        data.setdefault("topic", topic)
        event = FeedEventIn.model_validate(data)
        return await self.ingest_event(event)

    def _parse_propose_node(self, topic: str) -> str:
        match = _PROPOSE_TOPIC_RE.fullmatch(topic)
        if match is None:
            raise FeedServiceError(
                f"tópico propose fora da allowlist: {topic!r}",
                status_code=422,
            )
        node_id = match.group(1)
        if node_id not in _VALID_SOURCE_NODES:
            raise FeedServiceError(
                f"node_id propose desconhecido: {node_id!r}",
                status_code=422,
            )
        return node_id

    def _check_propose_rate(self, node_id: str) -> None:
        # Monotonic: NTP/wall clock não reinicia a janela de taxa.
        now = time.monotonic()
        window_start = now - self.propose_rate_window_s
        hits = [t for t in self._propose_hits.get(node_id, []) if t >= window_start]
        if len(hits) >= self.propose_rate_limit:
            self._propose_hits[node_id] = hits
            raise FeedServiceError(
                f"rate limit propose excedido para nó {node_id}",
                status_code=429,
            )
        global_hits = [t for t in self._propose_global_hits if t >= window_start]
        if len(global_hits) >= self.propose_global_rate_limit:
            self._propose_global_hits = global_hits
            raise FeedServiceError(
                "rate limit propose global excedido na janela",
                status_code=429,
            )
        hits.append(now)
        self._propose_hits[node_id] = hits
        global_hits.append(now)
        self._propose_global_hits = global_hits

    async def _check_pending_ceiling(self, node_id: str) -> None:
        pending_node = await self.store.count(
            status="pending", source_node=node_id
        )
        awaiting_node = await self.store.count(
            status="awaiting_approval", source_node=node_id
        )
        open_node = pending_node + awaiting_node
        if open_node >= self.propose_max_pending_per_node:
            raise FeedServiceError(
                f"teto de cards pending do nó {node_id} excedido "
                f"({open_node}>={self.propose_max_pending_per_node})",
                status_code=429,
            )
        pending = await self.store.count(status="pending")
        awaiting = await self.store.count(status="awaiting_approval")
        total_open = pending + awaiting
        if total_open >= self.propose_max_pending:
            raise FeedServiceError(
                f"teto de cards pending excedido ({total_open}>={self.propose_max_pending})",
                status_code=429,
            )

    def _log_propose_reject(
        self,
        *,
        node_id: str | None,
        size: int,
        code: int,
        exc: BaseException,
    ) -> None:
        """Registra rejeição sem payload nem str(exc)."""

        logger.warning(
            "MQTT propose descartado type=%s node_id=%s size=%s code=%s",
            type(exc).__name__,
            node_id or "-",
            size,
            code,
        )

    async def ingest_propose_mqtt(
        self, topic: str, payload: str | bytes
    ) -> FeedItem:
        """Ponte MQTT → `create_item` como PROPOSTA pendente.

        Nunca aprova/dispensa/reverte. Campos de aprovação/status → rejeição.
        """

        node_id: str | None = None
        size = 0
        try:
            raw = payload.decode("utf-8") if isinstance(payload, bytes) else payload
            size = len(raw.encode("utf-8"))
            node_id = self._parse_propose_node(topic)
            if size > self.propose_max_bytes:
                raise FeedServiceError(
                    f"payload propose excede teto de {self.propose_max_bytes} bytes",
                    status_code=422,
                )
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise FeedServiceError(
                    "payload propose deve ser objeto JSON",
                    status_code=422,
                )
            try:
                forbidden_paths = find_forbidden_feed_keys(data)
            except FeedProposeDepthError as exc:
                raise FeedServiceError(str(exc), status_code=422) from exc
            if forbidden_paths:
                raise FeedServiceError(
                    "propose rejeitado: campos proibidos "
                    + ",".join(forbidden_paths),
                    status_code=422,
                )
            proposal = FeedProposeIn.model_validate(data)
            action_name = proposal.action_payload.action
            if action_name not in self._handlers:
                raise FeedServiceError(
                    f"ação desconhecida rejeitada na entrada: {action_name}",
                    status_code=422,
                )
            existing = await self.store.get_by_idempotency(
                source_node=node_id,
                idempotency_key=proposal.idempotency_key,
            )
            if existing is not None:
                return existing
            await self._check_pending_ceiling(node_id)
            self._check_propose_rate(node_id)
            action_payload = proposal.action_payload.model_dump(mode="python")
            try:
                return await self.create_item(
                    FeedItemCreate(
                        source_node=node_id,  # type: ignore[arg-type]
                        category=proposal.category,
                        summary=proposal.summary,
                        action_payload=action_payload,
                        status="pending",
                        topic=topic,
                        idempotency_key=proposal.idempotency_key,
                    )
                )
            except sqlite3.IntegrityError:
                # Corrida: outro propose gravou a mesma (node, key).
                raced = await self.store.get_by_idempotency(
                    source_node=node_id,
                    idempotency_key=proposal.idempotency_key,
                )
                if raced is not None:
                    return raced
                raise
        except FeedServiceError as exc:
            self._log_propose_reject(
                node_id=node_id, size=size, code=exc.status_code, exc=exc
            )
            raise
        except FeedProposeDepthError as exc:
            mapped = FeedServiceError(str(exc), status_code=422)
            self._log_propose_reject(node_id=node_id, size=size, code=422, exc=mapped)
            raise mapped from exc
        except ValidationError as exc:
            # Motivo explícito só com loc/tipo — sem input/valores do payload.
            parts: list[str] = []
            for err in exc.errors():
                loc = ".".join(str(x) for x in err.get("loc", ()))
                typ = str(err.get("type") or "invalid")
                parts.append(f"{loc}:{typ}" if loc else typ)
            mapped = FeedServiceError(
                "propose rejeitado: schema " + (",".join(parts) or "invalid"),
                status_code=422,
            )
            self._log_propose_reject(
                node_id=node_id, size=size, code=422, exc=mapped
            )
            raise mapped from exc
        except Exception as exc:  # noqa: BLE001
            self._log_propose_reject(node_id=node_id, size=size, code=422, exc=exc)
            raise FeedServiceError(
                "propose inválido",
                status_code=422,
            ) from exc

    async def list_items(
        self,
        *,
        limit: int = 50,
        status: str | None = None,
    ) -> tuple[list[FeedItem], int]:
        items = await self.store.list_items(limit=limit, status=status)  # type: ignore[arg-type]
        total = await self.store.count(status=status)  # type: ignore[arg-type]
        return items, total

    async def get_item(self, item_id: str) -> FeedItem:
        item = await self.store.get(item_id)
        if item is None:
            raise FeedServiceError("item do feed não encontrado", status_code=404)
        return item

    def spawn_background(self, item_id: str) -> asyncio.Task[Any]:
        task = asyncio.create_task(self._run_background(item_id), name=f"feed-bg-{item_id}")
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)
        return task

    async def _run_background(self, item_id: str) -> FeedItem:
        item = await self.get_item(item_id)
        running = await self.store.update(item_id, status="running")
        assert running is not None
        await self._broadcast(running)
        try:
            _validate_client_approval_flags(running.action_payload)
            if _server_requires_approval(running.action_payload):
                # Preparação apenas — side effects ficam para approve (HITL).
                result = {
                    "ok": True,
                    "prepared": True,
                    "action": running.action_payload.get("action"),
                    "item_id": item.id,
                }
                status = "awaiting_approval"
            else:
                result = await self._execute_action(running)
                status = "done"
            updated = await self.store.update(
                item_id,
                status=status,
                result=result,
            )
            assert updated is not None
            await self._publish_mqtt(updated)
            await self._broadcast(updated)
            return updated
        except Exception as exc:  # noqa: BLE001
            failed = await self.store.update(
                item_id,
                status="failed",
                result={"error": str(exc)},
            )
            assert failed is not None
            await self._publish_mqtt(failed)
            await self._broadcast(failed)
            return failed

    async def approve(self, item_id: str) -> FeedItem:
        item = await self.get_item(item_id)
        if item.status not in {"awaiting_approval", "pending"}:
            raise FeedServiceError(
                f"item não está aguardando aprovação (status={item.status})"
            )
        # Marca approved antes de executar para bloquear approve duplicado concorrente.
        claimed = await self.store.update(
            item_id,
            status="approved",
            result={**item.result, "approve_claimed_at": _utc_now().isoformat()},
        )
        assert claimed is not None
        try:
            result = await self._execute_action(claimed)
        except Exception:
            # Devolve a awaiting_approval se a execução falhar antes do done.
            await self.store.update(
                item_id,
                status="awaiting_approval",
                result={**claimed.result, "approve_error": True},
            )
            raise
        done = await self.store.update(
            item_id,
            status="done",
            result={
                **claimed.result,
                **result,
                "approved_at": _utc_now().isoformat(),
            },
        )
        assert done is not None
        await self._publish_mqtt(done)
        await self._broadcast(done)
        return done

    async def dismiss(self, item_id: str) -> FeedItem:
        item = await self.get_item(item_id)
        if item.status in {"done", "dismissed", "reverted"}:
            raise FeedServiceError(f"item já finalizado (status={item.status})")
        updated = await self.store.update(
            item_id,
            status="dismissed",
            result={**item.result, "dismissed_at": _utc_now().isoformat()},
        )
        assert updated is not None
        await self._publish_mqtt(updated)
        await self._broadcast(updated)
        return updated

    async def revert(self, item_id: str) -> FeedItem:
        """Restaura apenas a mudança deste item via old_value no result.

        Não usa a pilha global undo_last() — evita desfazer outro card.
        """

        item = await self.get_item(item_id)
        action = str(item.action_payload.get("action") or "")
        if action != "system_intent":
            raise FeedServiceError("somente ações system_intent são reversíveis aqui")
        if item.status == "reverted":
            raise FeedServiceError("item já revertido")
        snapshot = item.result if isinstance(item.result, dict) else {}
        key = snapshot.get("key")
        if "old_value" not in snapshot or not isinstance(key, str):
            raise FeedServiceError(
                "item sem snapshot old_value para revert por card",
                status_code=409,
            )
        old_value = snapshot.get("old_value")
        try:
            change = self.intent.apply(
                key,  # type: ignore[arg-type]
                old_value,
                reason=f"revert:{item_id}",
            )
        except IntentControlError as exc:
            raise FeedServiceError(str(exc)) from exc
        updated = await self.store.update(
            item_id,
            status="reverted",
            result={
                **item.result,
                "reverted": {
                    "key": change.key,
                    "old_value": change.old_value,
                    "new_value": change.new_value,
                    "timestamp": change.timestamp,
                    "item_id": item_id,
                },
            },
        )
        assert updated is not None
        await self._publish_mqtt(updated)
        await self._broadcast(updated)
        return updated

    async def _execute_action(self, item: FeedItem) -> dict[str, Any]:
        action = str(item.action_payload.get("action") or "noop")
        handler = self._handlers.get(action)
        if handler is None:
            raise FeedServiceError(f"ação desconhecida: {action}")
        return await handler(item)

    async def _handle_noop(self, item: FeedItem) -> dict[str, Any]:
        return {"ok": True, "action": "noop", "item_id": item.id}

    async def _handle_system_intent(self, item: FeedItem) -> dict[str, Any]:
        params = item.action_payload.get("params") or {}
        if not isinstance(params, dict):
            raise FeedServiceError("params de system_intent inválidos")
        key = params.get("key")
        if key == "undo":
            # Bypass da pilha global não é permitido via Feed (use POST .../revert).
            raise FeedServiceError(
                "params.key=undo rejeitado; use POST /api/v1/feed/{id}/revert",
                status_code=422,
            )
        if not isinstance(key, str):
            raise FeedServiceError("system_intent exige params.key")
        value = params.get("value")
        reason = str(params.get("reason") or f"feed:{item.id}")
        try:
            change = self.intent.apply(key, value, reason=reason)  # type: ignore[arg-type]
        except IntentControlError as exc:
            raise FeedServiceError(str(exc)) from exc
        return {
            "ok": True,
            "action": "apply",
            "key": change.key,
            "old_value": change.old_value,
            "new_value": change.new_value,
            "timestamp": change.timestamp,
        }
