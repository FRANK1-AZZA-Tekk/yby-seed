"""Rotas FastAPI do supervisor local (`/api/v1/supervisor/*`)."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, Field, ValidationError

from src.supervisor.engine import Supervisor, SupervisorError, decode_wasm_b64

COCKPIT_ACTION_HEADER = "X-YBY-Cockpit-Action"
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "testserver"}


class DeployRequest(BaseModel):
    spec: dict[str, Any]
    version_id: str | None = Field(default=None, max_length=64)
    wasm_b64: str | None = None
    sha256: str | None = Field(default=None, max_length=64)
    approve_escalation: bool = False
    queue_approval_on_escalation: bool = True
    test_mode: str | None = None


class ExecuteRequest(BaseModel):
    function: str = Field(default="run", max_length=80)
    input: str = Field(default="", max_length=65536)
    skill_id: str | None = Field(default=None, max_length=80)
    test_mode: str | None = None


class RollbackRequest(BaseModel):
    reason: str = Field(default="rollback manual", max_length=400)


class ApprovalDecisionRequest(BaseModel):
    confirmed: bool = False
    expected_sha256: str = Field(default="", max_length=64)


class ApprovalRejectRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=400)


def _http_error(exc: SupervisorError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.as_dict())


def require_loopback_host(request: Request) -> None:
    host = (request.headers.get("host") or "").split("%")[0]
    hostname = host.rsplit(":", 1)[0].strip("[]").lower() if host else ""
    if hostname and hostname not in _LOOPBACK_HOSTS:
        raise HTTPException(
            status_code=403,
            detail={
                "ok": False,
                "message": "ações do cockpit só são aceitas em loopback (127.0.0.1).",
            },
        )


async def read_json_object(request: Request) -> dict[str, Any]:
    raw = await request.body()
    if not raw:
        return {}
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=400,
            detail={"ok": False, "message": "JSON inválido no corpo da ação."},
        ) from exc
    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=400,
            detail={"ok": False, "message": "o corpo JSON deve ser um objeto."},
        )
    return payload


def require_cockpit_mutation(request: Request) -> None:
    """Exige JSON + cabeçalho anti-CSRF local nas ações mutáveis da UI."""

    require_loopback_host(request)
    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if content_type != "application/json":
        raise HTTPException(
            status_code=415,
            detail={
                "ok": False,
                "message": "Content-Type deve ser application/json.",
            },
        )
    if request.headers.get(COCKPIT_ACTION_HEADER) != "1":
        raise HTTPException(
            status_code=403,
            detail={
                "ok": False,
                "message": "cabeçalho anti-CSRF X-YBY-Cockpit-Action: 1 é obrigatório.",
            },
        )


def create_supervisor_router(supervisor: Supervisor) -> APIRouter:
    router = APIRouter(prefix="/api/v1/supervisor", tags=["supervisor"])

    @router.get("/status")
    async def status() -> dict[str, Any]:
        return supervisor.status()

    @router.get("/events")
    async def events(
        limit: int = Query(default=100, ge=1, le=200),
        event_type: str | None = Query(default=None, max_length=64),
        app_id: str | None = Query(default=None, max_length=80),
    ) -> dict[str, Any]:
        try:
            if app_id:
                from src.supervisor.store import validate_app_id

                app_id = validate_app_id(app_id)
            return supervisor.list_events(limit=limit, event_type=event_type, app_id=app_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail={"ok": False, "message": str(exc)}) from exc

    @router.get("/approvals")
    async def approvals(status: str | None = Query(default=None, max_length=32)) -> dict[str, Any]:
        return supervisor.list_approvals(status=status)

    @router.post("/approvals/{approval_id}/approve")
    async def approve_approval(approval_id: str, request: Request) -> dict[str, Any]:
        require_cockpit_mutation(request)
        try:
            body = ApprovalDecisionRequest.model_validate(await read_json_object(request))
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail=exc.errors()) from exc
        try:
            return supervisor.approve_escalation(
                approval_id,
                confirmed=body.confirmed,
                expected_sha256=body.expected_sha256,
            )
        except SupervisorError as exc:
            raise _http_error(exc) from exc

    @router.post("/approvals/{approval_id}/reject")
    async def reject_approval(approval_id: str, request: Request) -> dict[str, Any]:
        require_cockpit_mutation(request)
        payload = await read_json_object(request)
        try:
            body = ApprovalRejectRequest.model_validate(payload)
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail=exc.errors()) from exc
        try:
            return supervisor.reject_approval(approval_id, reason=body.reason)
        except SupervisorError as exc:
            raise _http_error(exc) from exc

    @router.get("/apps/{app_id}/history")
    async def history(app_id: str) -> dict[str, Any]:
        try:
            return supervisor.history(app_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail={"ok": False, "message": str(exc)}) from exc

    @router.post("/apps/{app_id}/deploy")
    async def deploy(app_id: str, body: DeployRequest) -> dict[str, Any]:
        try:
            wasm = decode_wasm_b64(body.wasm_b64)
            return supervisor.deploy(
                app_id,
                body.spec,
                version_id=body.version_id,
                wasm_bytes=wasm,
                sha256=body.sha256,
                approve_escalation=body.approve_escalation,
                test_mode=body.test_mode,
                queue_approval_on_escalation=body.queue_approval_on_escalation,
            )
        except SupervisorError as exc:
            raise _http_error(exc) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail={"ok": False, "message": str(exc)},
            ) from exc

    @router.post("/apps/{app_id}/execute")
    async def execute(app_id: str, body: ExecuteRequest) -> dict[str, Any]:
        try:
            return supervisor.execute(
                app_id,
                function=body.function,
                input_data=body.input,
                skill_id=body.skill_id,
                test_mode=body.test_mode,
            )
        except SupervisorError as exc:
            raise _http_error(exc) from exc

    @router.post("/apps/{app_id}/rollback")
    async def rollback(app_id: str, request: Request) -> dict[str, Any]:
        require_cockpit_mutation(request)
        payload = await read_json_object(request)
        try:
            body = RollbackRequest.model_validate(payload or {"reason": "rollback manual"})
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail=exc.errors()) from exc
        try:
            return supervisor.rollback(app_id, reason=body.reason, automatic=False)
        except SupervisorError as exc:
            raise _http_error(exc) from exc

    @router.post("/apps/{app_id}/unquarantine")
    async def unquarantine(app_id: str, request: Request) -> dict[str, Any]:
        require_cockpit_mutation(request)
        await read_json_object(request)
        try:
            return supervisor.unquarantine(app_id)
        except SupervisorError as exc:
            raise _http_error(exc) from exc

    return router


def include_supervisor(app: FastAPI, supervisor: Supervisor) -> None:
    app.include_router(create_supervisor_router(supervisor))
    app.state.supervisor = supervisor
