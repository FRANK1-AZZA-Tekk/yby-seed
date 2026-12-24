"""Rotas FastAPI do supervisor local (`/api/v1/supervisor/*`)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, FastAPI, HTTPException
from pydantic import BaseModel, Field

from src.supervisor.engine import Supervisor, SupervisorError, decode_wasm_b64


class DeployRequest(BaseModel):
    spec: dict[str, Any]
    version_id: str | None = Field(default=None, max_length=64)
    wasm_b64: str | None = None
    sha256: str | None = Field(default=None, max_length=64)
    approve_escalation: bool = False
    test_mode: str | None = None


class ExecuteRequest(BaseModel):
    function: str = Field(default="run", max_length=80)
    input: str = Field(default="", max_length=65536)
    skill_id: str | None = Field(default=None, max_length=80)
    test_mode: str | None = None


class RollbackRequest(BaseModel):
    reason: str = Field(default="rollback manual", max_length=400)


def _http_error(exc: SupervisorError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.as_dict())


def create_supervisor_router(supervisor: Supervisor) -> APIRouter:
    router = APIRouter(prefix="/api/v1/supervisor", tags=["supervisor"])

    @router.get("/status")
    async def status() -> dict[str, Any]:
        return supervisor.status()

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
    async def rollback(app_id: str, body: RollbackRequest | None = None) -> dict[str, Any]:
        reason = body.reason if body is not None else "rollback manual"
        try:
            return supervisor.rollback(app_id, reason=reason, automatic=False)
        except SupervisorError as exc:
            raise _http_error(exc) from exc

    @router.post("/apps/{app_id}/unquarantine")
    async def unquarantine(app_id: str) -> dict[str, Any]:
        try:
            return supervisor.unquarantine(app_id)
        except SupervisorError as exc:
            raise _http_error(exc) from exc

    return router


def include_supervisor(app: FastAPI, supervisor: Supervisor) -> None:
    app.include_router(create_supervisor_router(supervisor))
    app.state.supervisor = supervisor
