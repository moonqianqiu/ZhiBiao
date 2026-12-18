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
    "/api/docs",
    "/api/auth/status",
    "/api/auth/login",
    "/api/auth/bootstrap",
    "/api/auth/logout",
}
READ_METHODS = {"GET", "HEAD", "OPTIONS"}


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
        if not path.startswith("/api/") or path in PUBLIC_API or method == "OPTIONS":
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

        if path.startswith("/api/users") and not actor.is_admin:
            await self._deny(scope, receive, send, 403, "forbidden", "只有管理员可以管理用户")
            return
        if actor.is_viewer and method not in READ_METHODS and path != "/api/auth/password":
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