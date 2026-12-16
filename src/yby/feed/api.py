"""Rotas locais do hub. O relógio e o deck não usam HTTP: só MQTT."""

from __future__ import annotations

import os
from collections.abc import Mapping

from fastapi import APIRouter, FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from src.gateway.auth import check_token
from src.yby.feed.schemas import FeedCard, FeedPayloadError, FeedTopicError
from src.yby.feed.service import FeedHub


class PublishFeedCardRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node_id: str
    broadcast: bool = False
    card: FeedCard


class PublishFeedCardResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: str
    payload: str
    nbytes: int
    haptic: bool
    ring_len: int
    broadcast: bool


def _resolve_feed_token(
    expected_token: str | None,
    environ: Mapping[str, str] | None = None,
) -> str:
    if expected_token is not None:
        return expected_token.strip()
    source = environ if environ is not None else os.environ
    return source.get("YBY_FEED_TOKEN", "").strip()


def _check_optional_token(request: Request, expected_token: str) -> None:
    if not expected_token:
        return
    ok, status_code, detail = check_token(request.headers, expected_token)
    if not ok:
        raise HTTPException(status_code=status_code, detail=detail)


def create_feed_router(
    hub: FeedHub,
    *,
    expected_token: str | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1/feed", tags=["feed"])

    @router.post("/cards", response_model=PublishFeedCardResponse)
    async def publish_card(
        body: PublishFeedCardRequest,
        request: Request,
    ) -> PublishFeedCardResponse:
        _check_optional_token(request, _resolve_feed_token(expected_token))
        try:
            published = await hub.publish_card(
                body.card,
                body.node_id,
                broadcast=body.broadcast,
            )
        except FeedPayloadError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except FeedTopicError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return PublishFeedCardResponse(
            topic=published.topic,
            payload=published.payload,
            nbytes=published.nbytes,
            haptic=published.haptic,
            ring_len=published.ring_len,
            broadcast=published.broadcast,
        )

    @router.get("/nodes/{node_id}")
    async def node_queue(node_id: str, request: Request) -> dict[str, object]:
        _check_optional_token(request, _resolve_feed_token(expected_token))
        try:
            ring = hub.ring_for(node_id)
        except FeedTopicError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        cards = [card.model_dump(mode="json") for card in ring.cards]
        return {
            "node_id": node_id,
            "cursor": ring.cursor,
            "cards": cards,
            "mqtt_online": bool(hub.presence.get(node_id, False)),
        }

    return router


def create_feed_app(
    *,
    hub: FeedHub | None = None,
    expected_token: str | None = None,
) -> FastAPI:
    app = FastAPI(title="YBY Agent Feed", version="0.1.0")
    if hub is None:
        from src.yby.audio.mqtt_bus import InMemoryMqttBus

        hub = FeedHub(InMemoryMqttBus())
    app.include_router(create_feed_router(hub, expected_token=expected_token))
    return app
