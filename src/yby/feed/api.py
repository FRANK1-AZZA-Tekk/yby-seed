"""Router FastAPI do Agent Feed (`/api/v1/feed`)."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import AsyncIterator, Mapping

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from src.gateway.auth import check_token
from src.yby.feed.schemas import (
    FeedDecisionResponse,
    FeedEventIn,
    FeedItem,
    FeedItemCreate,
    FeedListResponse,
)
from src.yby.feed.service import FeedService, FeedServiceError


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


def _check_optional_token(request: Request, expected_token: str) -> None:
    if not expected_token:
        return
    ok, status_code, detail = check_token(request.headers, expected_token)
    if not ok:
        raise HTTPException(status_code=status_code, detail=detail)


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
        _check_optional_token(request, _resolve_feed_token(expected_token))
        items, total = await service.list_items(limit=limit, status=status)
        return FeedListResponse(items=items, total=total)

    @router.post("", response_model=FeedItem, status_code=201)
    async def create_feed_item(
        body: FeedItemCreate,
        request: Request,
    ) -> FeedItem:
        _check_optional_token(request, _resolve_feed_token(expected_token))
        return await service.create_item(body)

    @router.post("/events", response_model=FeedItem, status_code=201)
    async def ingest_event(body: FeedEventIn, request: Request) -> FeedItem:
        _check_optional_token(request, _resolve_feed_token(expected_token))
        return await service.ingest_event(body)

    @router.get("/stream/sse")
    async def feed_sse(request: Request) -> StreamingResponse:
        """SSE local para atualização em tempo real do cockpit (sem nuvem)."""

        _check_optional_token(request, _resolve_feed_token(expected_token))
        queue = service.subscribe()

        async def event_gen() -> AsyncIterator[str]:
            try:
                yield "event: ready\ndata: {\"ok\": true}\n\n"
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        item = await asyncio.wait_for(queue.get(), timeout=15.0)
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
        _check_optional_token(request, _resolve_feed_token(expected_token))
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
        _check_optional_token(request, _resolve_feed_token(expected_token))
        try:
            item = await service.approve(item_id)
        except FeedServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
        note = (body.note if body else "") or ""
        detail = "aprovado" if not note else f"aprovado: {note}"
        return FeedDecisionResponse(ok=True, item=item, detail=detail)

    @router.post("/{item_id}/dismiss", response_model=FeedDecisionResponse)
    async def dismiss_item(item_id: str, request: Request) -> FeedDecisionResponse:
        _check_optional_token(request, _resolve_feed_token(expected_token))
        try:
            item = await service.dismiss(item_id)
        except FeedServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
        return FeedDecisionResponse(ok=True, item=item, detail="dismissed")

    @router.post("/{item_id}/revert", response_model=FeedDecisionResponse)
    async def revert_item(item_id: str, request: Request) -> FeedDecisionResponse:
        _check_optional_token(request, _resolve_feed_token(expected_token))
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
