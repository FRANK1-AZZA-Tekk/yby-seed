"""Router FastAPI do Agent Feed (`/api/v1/feed`)."""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator, Mapping

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from src.gateway.auth import check_token
from src.gateway.queue_batch import queue_get_lossless
from src.yby.feed.schemas import (
    FeedDecisionResponse,
    FeedEventIn,
    FeedItem,
    FeedItemCreate,
    FeedListResponse,
)
from src.yby.feed.service import FeedService, FeedServiceError

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})


class FeedApproveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str = Field(default="", max_length=200)


def _resolve_feed_token(
    expected_token: str | None,
    environ: Mapping[str, str] | None = None,
) -> str:
    if expected_token is not None:
        return expected_token.strip()
    source = environ if environ is not None else os.environ
    return (
        source.get("YBY_FEED_TOKEN")
        or source.get("YBY_COCKPIT_TOKEN")
        or ""
    ).strip()


def _allow_open_enabled(environ: Mapping[str, str] | None = None) -> bool:
    source = environ if environ is not None else os.environ
    return source.get("YBY_FEED_ALLOW_OPEN", "").strip() in {"1", "true", "TRUE", "yes"}


def _is_loopback_request(request: Request) -> bool:
    client = request.client
    if client is None:
        return False
    host = (client.host or "").strip().lower()
    return host in _LOOPBACK_HOSTS


def _open_dev_mode_ok(request: Request, environ: Mapping[str, str] | None = None) -> bool:
    """Modo aberto só com YBY_FEED_ALLOW_OPEN=1 e peer loopback."""

    return _allow_open_enabled(environ) and _is_loopback_request(request)


def _require_feed_token(request: Request, expected_token: str) -> None:
    """Fail-closed: sem token configurado → 503; token errado → 401.

    Escape de desenvolvimento: YBY_FEED_ALLOW_OPEN=1 + loopback.
    """

    if not expected_token:
        if _open_dev_mode_ok(request):
            return
        raise HTTPException(
            status_code=503,
            detail="YBY_FEED_TOKEN/YBY_COCKPIT_TOKEN não configurado",
        )
    ok, status_code, detail = check_token(request.headers, expected_token)
    if not ok:
        raise HTTPException(status_code=status_code, detail=detail)


def _check_read_token(request: Request, expected_token: str) -> None:
    """GET/SSE: abertos só com ALLOW_OPEN+loopback; senão exigem token."""

    if _open_dev_mode_ok(request):
        return
    _require_feed_token(request, expected_token)


def create_feed_router(
    service: FeedService,
    *,
    expected_token: str | None = None,
) -> APIRouter:
    """Monta rotas do Agent Feed sob `/api/v1/feed`."""

    router = APIRouter(prefix="/api/v1/feed", tags=["feed", "cockpit"])

    @router.get("", response_model=FeedListResponse)
    async def list_feed(
        request: Request,
        limit: int = Query(default=50, ge=1, le=200),
        status: str | None = Query(default=None),
    ) -> FeedListResponse:
        _check_read_token(request, _resolve_feed_token(expected_token))
        items, total = await service.list_items(limit=limit, status=status)
        return FeedListResponse(items=items, total=total)

    @router.post("", response_model=FeedItem, status_code=201)
    async def create_feed_item(
        body: FeedItemCreate,
        request: Request,
    ) -> FeedItem:
        _require_feed_token(request, _resolve_feed_token(expected_token))
        try:
            return await service.create_item(body)
        except FeedServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    @router.post("/events", response_model=FeedItem, status_code=201)
    async def ingest_event(body: FeedEventIn, request: Request) -> FeedItem:
        _require_feed_token(request, _resolve_feed_token(expected_token))
        try:
            return await service.ingest_event(body)
        except FeedServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    @router.get("/stream/sse")
    async def feed_sse(request: Request) -> StreamingResponse:
        """SSE local para atualização em tempo real do cockpit (sem nuvem)."""

        _check_read_token(request, _resolve_feed_token(expected_token))
        queue = service.subscribe()

        async def event_gen() -> AsyncIterator[str]:
            try:
                yield "event: ready\ndata: {\"ok\": true}\n\n"
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        item = await queue_get_lossless(queue, timeout=15.0)
                    except TimeoutError:
                        yield "event: ping\ndata: {}\n\n"
                        continue
                    payload = json.dumps(item.model_dump(mode="json"), ensure_ascii=False)
                    yield f"event: feed\ndata: {payload}\n\n"
            finally:
                service.unsubscribe(queue)

        return StreamingResponse(
            event_gen(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @router.get("/{item_id}", response_model=FeedItem)
    async def get_item(item_id: str, request: Request) -> FeedItem:
        _check_read_token(request, _resolve_feed_token(expected_token))
        try:
            return await service.get_item(item_id)
        except FeedServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    @router.post("/{item_id}/approve", response_model=FeedDecisionResponse)
    async def approve_item(
        item_id: str,
        request: Request,
        body: FeedApproveBody | None = None,
    ) -> FeedDecisionResponse:
        _require_feed_token(request, _resolve_feed_token(expected_token))
        try:
            item = await service.approve(item_id)
        except FeedServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
        note = (body.note if body else "") or ""
        detail = "aprovado" if not note else f"aprovado: {note}"
        return FeedDecisionResponse(ok=True, item=item, detail=detail)

    @router.post("/{item_id}/dismiss", response_model=FeedDecisionResponse)
    async def dismiss_item(item_id: str, request: Request) -> FeedDecisionResponse:
        _require_feed_token(request, _resolve_feed_token(expected_token))
        try:
            item = await service.dismiss(item_id)
        except FeedServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
        return FeedDecisionResponse(ok=True, item=item, detail="dismissed")

    @router.post("/{item_id}/revert", response_model=FeedDecisionResponse)
    async def revert_item(item_id: str, request: Request) -> FeedDecisionResponse:
        _require_feed_token(request, _resolve_feed_token(expected_token))
        try:
            item = await service.revert(item_id)
        except FeedServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
        return FeedDecisionResponse(ok=True, item=item, detail="reverted")

    return router


def create_feed_app(
    *,
    service: FeedService | None = None,
    expected_token: str | None = None,
) -> FastAPI:
    """Fábrica FastAPI standalone do Feed (testes / uvicorn --factory)."""

    app = FastAPI(title="YBY Agent Feed", version="0.1.0")
    feed = service or FeedService()
    app.include_router(create_feed_router(feed, expected_token=expected_token))
    return app
