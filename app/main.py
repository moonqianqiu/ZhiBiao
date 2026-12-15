"""FastAPI 应用：挂 API 路由，并在有前端构建产物时直接托管静态页面。"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import bidcheck as bidcheck_routes
from app.api.routes import bidder as bidder_routes
from app.api.routes import jobs as job_routes
from app.api.routes import tenders as tender_routes
from app.config import PROJECT_ROOT

DIST = PROJECT_ROOT / "frontend" / "dist"


def create_app() -> FastAPI:
    app = FastAPI(title="智标", description="招投标文档智能处理平台", version="0.1.0")

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(tender_routes.router, prefix="/api")
    app.include_router(bidder_routes.router, prefix="/api")
    app.include_router(job_routes.router, prefix="/api")
    app.include_router(bidcheck_routes.router, prefix="/api")

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    if DIST.exists():
        app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str) -> FileResponse:
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404)
            target = (DIST / full_path).resolve()
            if full_path and target.is_file() and DIST.resolve() in target.parents:
                return FileResponse(target)
            return FileResponse(DIST / "index.html")

    return app


app = create_app()
