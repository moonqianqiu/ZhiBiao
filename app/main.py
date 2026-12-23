"""FastAPI 应用：挂 API 路由，并在有前端构建产物时直接托管静态页面。"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.api.auth_middleware import AuthMiddleware
from app.api.routes import auth as auth_routes
from app.api.routes import bidcheck as bidcheck_routes
from app.api.routes import bidder as bidder_routes
from app.api.routes import documents as document_routes
from app.api.routes import jobs as job_routes
from app.api.routes import knowledge as knowledge_routes
from app.api.routes import monitor as monitor_routes
from app.api.routes import ocr as ocr_routes
from app.api.routes import tenders as tender_routes
from app.api.routes import templates as template_routes
from app.api.routes import users as user_routes
from app.api.routes import workflow as workflow_routes
from app.config import PROJECT_ROOT

DIST = PROJECT_ROOT / "frontend" / "dist"
SWAGGER_DIR = PROJECT_ROOT / "app" / "static" / "swagger-ui"


def create_app() -> FastAPI:
    app = FastAPI(
        title="智标",
        description="招投标文档智能处理平台",
        version="0.8.4",
        docs_url=None,
        redoc_url=None,
    )

    # 先加认证再 CORS，确保 CORS 处于最外层（401/403 也能带跨域头）
    app.add_middleware(AuthMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(auth_routes.router, prefix="/api")
    app.include_router(user_routes.router, prefix="/api")
    app.include_router(tender_routes.router, prefix="/api")
    app.include_router(template_routes.router, prefix="/api")
    app.include_router(document_routes.router, prefix="/api")
    app.include_router(bidder_routes.router, prefix="/api")
    app.include_router(job_routes.router, prefix="/api")
    app.include_router(bidcheck_routes.router, prefix="/api")
    app.include_router(monitor_routes.router, prefix="/api")
    app.include_router(knowledge_routes.router, prefix="/api")
    app.include_router(ocr_routes.router, prefix="/api")
    app.include_router(workflow_routes.router, prefix="/api")

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    # 自托管 Swagger UI 静态资源，避免默认文档页依赖外网 CDN 导致空白
    app.mount("/swagger-ui", StaticFiles(directory=SWAGGER_DIR), name="swagger-ui")

    @app.get("/docs", include_in_schema=False)
    def api_docs() -> FileResponse:
        return FileResponse(SWAGGER_DIR / "index.html")

    @app.get("/api/docs", include_in_schema=False)
    def api_docs_alias() -> RedirectResponse:
        return RedirectResponse(url="/docs", status_code=307)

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
