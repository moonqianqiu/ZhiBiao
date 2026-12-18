"""本地账号登录、首次初始化与当前用户信息。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from app.api.schemas import (
    AuthStatusOut,
    BootstrapIn,
    LoginIn,
    PasswordChangeIn,
    UserOut,
)
from app.config import get_settings
from app.core.db import get_session
from app.core.models import User
from app.services import audit
from app.services import auth as auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


def user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        username=user.username,
        display_name=user.display_name or user.username,
        role=user.role,
        role_label=auth_service.ROLE_LABELS.get(user.role, user.role),
        is_active=user.is_active,
        created_at=user.created_at,
        last_login_at=user.last_login_at,
    )


def _token(request: Request) -> str | None:
    return request.cookies.get(get_settings().session_cookie_name)


@router.get("/status", response_model=AuthStatusOut)
def status(request: Request, session: Session = Depends(get_session)) -> AuthStatusOut:
    initialized = auth_service.user_count(session) > 0
    resolved = auth_service.resolve_session(session, _token(request)) if initialized else None
    return AuthStatusOut(
        initialized=initialized,
        authenticated=resolved is not None,
        user=user_out(resolved[1]) if resolved else None,
    )


@router.post("/bootstrap", response_model=AuthStatusOut, status_code=201)
def bootstrap(
    body: BootstrapIn,
    response: Response,
    session: Session = Depends(get_session),
) -> AuthStatusOut:
    """首次启动引导：只在没有任何账号时允许创建第一个管理员。"""
    if auth_service.user_count(session) > 0:
        raise HTTPException(
            status_code=409,
            detail={"code": "already_initialized", "message": "系统已初始化，请直接登录"},
        )
    try:
        user = auth_service.create_user(
            session,
            username=body.username,
            password=body.password,
            display_name=body.display_name,
            role="admin",
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail={"code": "invalid_input", "message": str(exc)}
        ) from exc
    token = auth_service.create_session(session, user)
    audit.record(
        session,
        "auth.bootstrap",
        object_type="user",
        object_id=user.id,
        actor_id=user.id,
        actor_name=user.display_name or user.username,
        detail={"username": user.username, "role": user.role},
    )
    session.commit()
    auth_service.set_session_cookie(response, token)
    return AuthStatusOut(initialized=True, authenticated=True, user=user_out(user))


@router.post("/login", response_model=AuthStatusOut)
def login(
    body: LoginIn,
    response: Response,
    session: Session = Depends(get_session),
) -> AuthStatusOut:
    user = auth_service.authenticate(session, body.username, body.password)
    if user is None:
        audit.record(
            session,
            "auth.login",
            object_type="user",
            result="error",
            actor_name=(body.username or "unknown")[:60],
            detail={"reason": "invalid_credentials"},
        )
        session.commit()
        raise HTTPException(
            status_code=401,
            detail={"code": "invalid_credentials", "message": "用户名或密码不正确，或账号已停用"},
        )
    token = auth_service.create_session(session, user)
    audit.record(
        session,
        "auth.login",
        object_type="user",
        object_id=user.id,
        actor_id=user.id,
        actor_name=user.display_name or user.username,
        detail={"username": user.username},
    )
    session.commit()
    auth_service.set_session_cookie(response, token)
    return AuthStatusOut(initialized=True, authenticated=True, user=user_out(user))


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
) -> dict[str, bool]:
    token = _token(request)
    resolved = auth_service.resolve_session(session, token)
    if resolved is not None:
        _, user = resolved
        audit.record(
            session,
            "auth.logout",
            object_type="user",
            object_id=user.id,
            actor_id=user.id,
            actor_name=user.display_name or user.username,
        )
    auth_service.revoke_session(session, token)
    session.commit()
    auth_service.clear_session_cookie(response)
    return {"ok": True}


@router.get("/me", response_model=UserOut)
def me(session: Session = Depends(get_session)) -> UserOut:
    actor = auth_service.current_actor()
    if actor is None or actor.id is None:
        raise HTTPException(
            status_code=401, detail={"code": "unauthorized", "message": "请先登录"}
        )
    user = session.get(User, actor.id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=401, detail={"code": "unauthorized", "message": "账号已停用"}
        )
    return user_out(user)


@router.post("/password", response_model=AuthStatusOut)
def change_password(
    body: PasswordChangeIn,
    response: Response,
    session: Session = Depends(get_session),
) -> AuthStatusOut:
    actor = auth_service.current_actor()
    if actor is None or actor.id is None:
        raise HTTPException(
            status_code=401, detail={"code": "unauthorized", "message": "请先登录"}
        )
    user = session.get(User, actor.id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail={"code": "unauthorized", "message": "账号已停用"})
    if not auth_service.verify_password(body.current_password, user.password_hash):
        raise HTTPException(
            status_code=400, detail={"code": "wrong_password", "message": "当前密码不正确"}
        )
    try:
        auth_service.set_password(session, user, body.new_password)
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail={"code": "invalid_input", "message": str(exc)}
        ) from exc
    # 改密会让旧会话全部失效，这里给当前浏览器重新签发一个，避免立刻被踢下线。
    token = auth_service.create_session(session, user)
    audit.record(
        session,
        "auth.password_change",
        object_type="user",
        object_id=user.id,
        detail={"username": user.username},
    )
    session.commit()
    auth_service.set_session_cookie(response, token)
    return AuthStatusOut(initialized=True, authenticated=True, user=user_out(user))