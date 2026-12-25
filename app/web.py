"""Serves the built web app, so the whole product is one deployment on one address."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from app.errors import AppError

DIST = Path(__file__).resolve().parent.parent / "web" / "dist"
_PAGE_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; font-src 'self' data:; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",  # a group link must not leak to other sites
    "Cache-Control": "no-cache",
}


def install_web(app: FastAPI) -> None:
    if not (DIST / "index.html").exists():

        @app.get("/", include_in_schema=False)
        async def docs() -> RedirectResponse:
            return RedirectResponse("/docs")

        return

    app.mount("/assets", StaticFiles(directory=DIST / "assets"))

    @app.get("/{path:path}", include_in_schema=False)
    async def page(path: str) -> Response:
        if path.startswith(("api/", "mcp")):
            raise AppError(404, "NOT_FOUND", "There is nothing at this address.")
        file = (DIST / path).resolve()
        if path and file.is_file() and file.is_relative_to(DIST):
            return FileResponse(file)
        return FileResponse(DIST / "index.html", headers=_PAGE_HEADERS)
