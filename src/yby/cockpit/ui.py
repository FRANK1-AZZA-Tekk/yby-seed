"""UI HTML local-first do cockpit, servida pelo FastAPI (sem bundler)."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse, Response

STATIC_DIR = Path(__file__).resolve().parent / "static"
COCKPIT_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "connect-src 'self'; "
    "img-src 'self'; "
    "font-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)


def _with_csp(response: Response) -> Response:
    response.headers["Content-Security-Policy"] = COCKPIT_CSP
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    return response


def include_cockpit_ui(app: FastAPI) -> None:
    """Monta a página do cockpit e os estáticos locais `/cockpit/static`."""

    if not STATIC_DIR.is_dir():
        return

    @app.get("/", response_class=HTMLResponse)
    @app.get("/cockpit", response_class=HTMLResponse)
    async def cockpit_page() -> HTMLResponse:
        html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        return _with_csp(HTMLResponse(html))  # type: ignore[return-value]

    @app.get("/cockpit/static/{asset_path:path}")
    async def cockpit_asset(asset_path: str) -> Response:
        target = (STATIC_DIR / asset_path).resolve()
        try:
            target.relative_to(STATIC_DIR.resolve())
        except ValueError:
            return _with_csp(Response(status_code=404))
        if not target.is_file():
            return _with_csp(Response(status_code=404))
        media = "text/css" if target.suffix == ".css" else None
        if target.suffix == ".js":
            media = "application/javascript"
        if target.suffix == ".svg":
            media = "image/svg+xml"
        return _with_csp(FileResponse(target, media_type=media))
