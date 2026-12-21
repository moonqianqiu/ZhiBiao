"""认证与角色中间件：本地会话 cookie，admin / editor / viewer 三档权限。"""

from __future__ import annotations

from http.cookies import SimpleCookie

from fastapi.responses import JSONResponse
from sqlalchemy import select

from app.config import get_settings
from app.core.db import SessionLocal
from app.core.models import User
from app.services.auth import actor_from_user, reset_actor, resolve_session, set_actor

PUBLIC_API = {
    "/api/health",
    "/api/auth/status",
    "/api/auth/login",
    "/api/auth/bootstrap",
    "/api/auth/logout",
}
READ_METHODS = {"GET", "HEAD", "OPTIONS"}
ADMIN_ONLY_PATHS = ("/docs", "/api/docs", "/openapi.json", "/swagger-ui")
ADMIN_ONLY_API = ("/api/users", "/api/audit", "/api/usage", "/api/openapi.json")
VIEWER_FORBIDDEN_API = ("/api/bidder", "/api/templates", "/api/knowledge", "/api/tenders/recycle-bin")


def _cookie_token(headers: list[tuple[bytes, bytes]]) -> str | None:
    cfg = get_settings()
    for key, value in headers:
        if key.lower() != b"cookie":
            continue
        jar = SimpleCookie()
        try:
            jar.load(value.decode("latin-1"))
        except Exception:  # noqa: BLE001 - 坏 cookie 当没有
            continue
        morsel = jar.get(cfg.session_cookie_name)
        if morsel is not None:
            return morsel.value
    return None


def _match(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix.rstrip("/") + "/")


class AuthMiddleware:
    """纯 ASGI 中间件：不改业务路由签名，按当前请求注入 actor 并做角色闸门。"""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path") or ""
        method = (scope.get("method") or "GET").upper()
        is_api = path.startswith("/api/")
        is_docs = any(_match(path, p) for p in ADMIN_ONLY_PATHS)
        if (not is_api and not is_docs) or path in PUBLIC_API or method == "OPTIONS":
            await self.app(scope, receive, send)
            return

        token = _cookie_token(scope.get("headers") or [])
        with SessionLocal() as session:
            initialized = session.scalar(select(User.id).limit(1)) is not None
            if not initialized:
                await self._deny(
                    scope, receive, send, 401, "setup_required", "请先初始化管理员账号"
                )
                return
            resolved = resolve_session(session, token)
            if resolved is None:
                await self._deny(
                    scope, receive, send, 401, "unauthorized", "登录已失效，请重新登录"
                )
                return
            _, user = resolved
            actor = actor_from_user(user)

        if is_docs and not actor.is_admin:
            await self._deny(scope, receive, send, 403, "forbidden", "只有管理员可以查看 API 文档")
            return
        if any(_match(path, p) for p in ADMIN_ONLY_API) and not actor.is_admin:
            await self._deny(scope, receive, send, 403, "forbidden", "只有管理员可以访问该功能")
            return
        if actor.is_viewer and any(_match(path, p) for p in VIEWER_FORBIDDEN_API):
            await self._deny(scope, receive, send, 403, "forbidden", "只读账号不能访问该功能")
            return
        if actor.is_viewer and method not in READ_METHODS and path != "/api/auth/password" and not (
            path == "/api/bidcheck" and method == "POST"
        ):
            await self._deny(scope, receive, send, 403, "read_only", "只读账号不能执行写入操作")
            return

        token_ctx = set_actor(actor)
        try:
            await self.app(scope, receive, send)
        finally:
            reset_actor(token_ctx)

    @staticmethod
    async def _deny(scope, receive, send, status: int, code: str, message: str) -> None:
        response = JSONResponse(
            status_code=status,
            content={"detail": {"code": code, "message": message}},
        )
        await response(scope, receive, send)