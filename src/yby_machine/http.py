"""HTTP fino: FastAPI /api/machine/* e /api/v1/share/{export,inspect,install}."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from src.supervisor.api import include_supervisor
from src.supervisor.engine import Supervisor, supervisor_from_env
from src.yby_machine.cache import create_translate_cache_from_env
from src.yby_machine.embedder import create_embedder_from_env
from src.yby_machine.pipeline import MachinePipeline
from src.yby_machine.ports import AppSummary
from src.yby_machine.share import export_share, inspect_share, install_share
from src.yby_machine.spec import YBYSpec, yby_spec_json_schema
from src.yby_machine.store_pgvector import create_spec_store_from_env
from src.yby_machine.translator import TranslateResult, prompt_to_spec_result


class GenerateRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=4000)


class GenerateResponse(BaseModel):
    app_id: str | None = None
    spec: YBYSpec
    files: dict[str, str]
    source: str = Field(description="reuse|cache|ollama|litellm|fallback — origem da spec")
    similarity: float | None = None
    created_at: str | None = None


class AppDetailResponse(BaseModel):
    app_id: str
    spec: YBYSpec
    files: dict[str, str]
    source: str
    created_at: str


class ShareExportRequest(BaseModel):
    spec: YBYSpec
    app_id: str = Field(min_length=1, max_length=80)
    app_version: str = Field(default="1.0.0", max_length=40)
    author_handle: str = Field(default="local", max_length=80)
    include_svg: bool = True
    localhost_link: bool = False


class ShareInspectRequest(BaseModel):
    envelope: str = Field(min_length=1)


class ShareInstallRequest(BaseModel):
    envelope: str = Field(min_length=1)
    approve_escalation: bool = False


async def _translate_via_module_hook(prompt: str) -> TranslateResult:
    """Resolve `prompt_to_spec_result` dinamicamente para suportar monkeypatch em testes."""

    return await prompt_to_spec_result(prompt, cache=None)


def _build_default_pipeline() -> MachinePipeline:
    return MachinePipeline(
        embedder=create_embedder_from_env(),
        store=create_spec_store_from_env(),
        cache=create_translate_cache_from_env(),
        translator=_translate_via_module_hook,
    )


def create_app(
    *,
    pipeline: MachinePipeline | None = None,
    supervisor: Supervisor | None = None,
) -> FastAPI:
    """App FastAPI do YBY Machine com lifespan leve só para fechar adapters opcionais."""

    active_pipeline = pipeline or _build_default_pipeline()
    active_supervisor = supervisor or supervisor_from_env()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            active_supervisor.shutdown()
            await active_pipeline.close()

    app = FastAPI(title="YBY Machine", version="0.2.0", lifespan=lifespan)
    app.state.pipeline = active_pipeline
    include_supervisor(app, active_supervisor)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "yby-machine"}

    @app.get("/api/machine/schema")
    async def schema() -> dict[str, Any]:
        """JSON Schema de YBYSpec (útil para clientes e docs)."""

        return yby_spec_json_schema()

    @app.post("/api/machine/generate", response_model=GenerateResponse)
    async def generate(body: GenerateRequest) -> GenerateResponse:
        result = await active_pipeline.generate(body.prompt)
        return GenerateResponse(
            app_id=result.app_id,
            spec=result.spec,
            files=result.files,
            source=result.source,
            similarity=result.similarity,
            created_at=result.created_at,
        )

    @app.get("/api/machine/apps", response_model=list[AppSummary])
    async def list_apps(limit: int = Query(default=50, ge=1, le=200)) -> list[AppSummary]:
        return await active_pipeline.list_apps(limit=limit)

    @app.get("/api/machine/apps/{app_id}", response_model=AppDetailResponse)
    async def get_app(app_id: str) -> AppDetailResponse:
        found = await active_pipeline.get_app(app_id)
        if found is None:
            raise HTTPException(status_code=404, detail="app não encontrado")
        record, files = found
        return AppDetailResponse(
            app_id=record.app_id,
            spec=record.spec,
            files=files,
            source=record.source,
            created_at=record.created_at,
        )

    @app.post("/api/v1/share/export")
    async def share_export(body: ShareExportRequest) -> dict[str, Any]:
        result = export_share(
            spec=body.spec,
            app_id=body.app_id,
            app_version=body.app_version,
            author_handle=body.author_handle,
            include_svg=body.include_svg,
            localhost_link=body.localhost_link,
        )
        return result.model_dump(mode="json")

    @app.post("/api/v1/share/inspect")
    async def share_inspect(body: ShareInspectRequest) -> dict[str, Any]:
        return inspect_share(body.envelope).model_dump(mode="json")

    @app.post("/api/v1/share/install")
    async def share_install(body: ShareInstallRequest) -> dict[str, Any]:
        result = install_share(
            body.envelope,
            approve_escalation=body.approve_escalation,
        )
        if not result.ok:
            raise HTTPException(status_code=400, detail=result.model_dump(mode="json"))
        return result.model_dump(mode="json")

    return app


app = create_app()


def generate_bundle_sync(prompt: str) -> dict[str, Any]:
    """Helper síncrono para CLI/testes (usa fallback se Ollama falhar)."""

    import asyncio

    async def _run() -> GenerateResponse:
        pipeline = _build_default_pipeline()
        try:
            result = await pipeline.generate(prompt)
            return GenerateResponse(
                app_id=result.app_id,
                spec=result.spec,
                files=result.files,
                source=result.source,
                similarity=result.similarity,
                created_at=result.created_at,
            )
        finally:
            await pipeline.close()

    result = asyncio.run(_run())
    return result.model_dump(mode="json")
