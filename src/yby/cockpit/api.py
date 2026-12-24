"""Router FastAPI do Cockpit PhoneBox (`/api/v1/cockpit/status` e `/api/v1/cockpit/webhook`)."""

from __future__ import annotations

import os
from collections.abc import Mapping

from fastapi import APIRouter, FastAPI, HTTPException, Request

from src.gateway.auth import check_token
from src.yby.cockpit.schemas import (
    CockpitStatusResponse,
    CockpitWebhookRequest,
    CockpitWebhookResponse,
)
from src.yby.cockpit.service import CockpitActionError, CockpitService
from src.yby.cockpit.ui import include_cockpit_ui
from src.supervisor.api import include_supervisor
from src.supervisor.engine import Supervisor, supervisor_from_env


def _resolve_cockpit_token(
    expected_token: str | None,
    environ: Mapping[str, str] | None = None,
) -> str:
    if expected_token is not None:
        return expected_token.strip()
    source = environ if environ is not None else os.environ
    return source.get("YBY_COCKPIT_TOKEN", "").strip()


def _check_optional_token(request: Request, expected_token: str) -> None:
    """Valida token via `check_token` somente quando `YBY_COCKPIT_TOKEN` estiver definido."""

    if not expected_token:
        return
    ok, status_code, detail = check_token(request.headers, expected_token)
    if not ok:
        raise HTTPException(status_code=status_code, detail=detail)


def create_cockpit_router(
    service: CockpitService,
    *,
    expected_token: str | None = None,
) -> APIRouter:
    """Monta rotas leves do PhoneBox sob `/api/v1/cockpit`."""

    router = APIRouter(prefix="/api/v1/cockpit", tags=["cockpit", "phonebox"])

    @router.get("/status", response_model=CockpitStatusResponse)
    async def cockpit_status(request: Request) -> CockpitStatusResponse:
        _check_optional_token(request, _resolve_cockpit_token(expected_token))
        return await service.get_status()

    @router.post("/webhook", response_model=CockpitWebhookResponse)
    async def cockpit_webhook(
        body: CockpitWebhookRequest,
        request: Request,
    ) -> CockpitWebhookResponse:
        _check_optional_token(request, _resolve_cockpit_token(expected_token))
        try:
            return await service.handle_webhook(body)
        except CockpitActionError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return router


def create_cockpit_app(
    *,
    service: CockpitService | None = None,
    expected_token: str | None = None,
    supervisor: Supervisor | None = None,
) -> FastAPI:
    """Fábrica FastAPI standalone pronta para `uvicorn --factory` do PhoneBox."""

    if service is None:
        from src.yby_machine.store_pgvector import create_spec_store_from_env

        service = CockpitService(spec_store=create_spec_store_from_env())

    active_supervisor = supervisor if supervisor is not None else supervisor_from_env()
    app = FastAPI(title="YBY Cockpit PhoneBox Bridge", version="0.2.0")
    app.include_router(create_cockpit_router(service, expected_token=expected_token))
    include_supervisor(app, active_supervisor)
    from src.yby_machine.http import include_share_routes

    include_share_routes(app, active_supervisor)
    include_cockpit_ui(app)
    return app

