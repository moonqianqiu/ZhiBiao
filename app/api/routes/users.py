"""管理员用户管理：创建、改角色/显示名/启停、重置密码、删除。"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.routes.auth import user_out
from app.api.schemas import UserCreateIn, UserOut, UserUpdateIn
from app.core.db import get_session
from app.core.models import User
from app.services import audit
from app.services import auth as auth_service

router = APIRouter(prefix="/users", tags=["users"])


def _require_admin() -> auth_service.Actor:
    actor = auth_service.current_actor()
    if actor is None or not actor.is_admin:
        raise HTTPException(
            status_code=403, detail={"code": "forbidden", "message": "只有管理员可以管理用户"}
        )
    return actor


def _get_user(session: Session, user_id: UUID) -> User:
    user = session.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=404, detail={"code": "user_not_found", "message": "用户不存在"}
        )
    return user


@router.get("", response_model=list[UserOut])
def list_users(
    session: Session = Depends(get_session),
    _: auth_service.Actor = Depends(_require_admin),
) -> list[UserOut]:
    rows = session.scalars(select(User).order_by(User.created_at.asc(), User.username.asc())).all()
    return [user_out(u) for u in rows]


@router.post("", response_model=UserOut, status_code=201)
def create_user(
    body: UserCreateIn,
    session: Session = Depends(get_session),
    _: auth_service.Actor = Depends(_require_admin),
) -> UserOut:
    try:
        user = auth_service.create_user(
            session,
            username=body.username,
            password=body.password,
            display_name=body.display_name,
            role=body.role,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail={"code": "invalid_input", "message": str(exc)}
        ) from exc
    audit.record(
        session,
        "user.create",
        object_type="user",
        object_id=user.id,
        detail={"username": user.username, "role": user.role, "display_name": user.display_name},
    )
    session.commit()
    return user_out(user)


@router.patch("/{user_id}", response_model=UserOut)
def update_user(
    user_id: UUID,
    body: UserUpdateIn,
    response: Response,
    session: Session = Depends(get_session),
    actor: auth_service.Actor = Depends(_require_admin),
) -> UserOut:
    user = _get_user(session, user_id)
    changed: list[str] = []
    try:
        if body.display_name is not None:
            user.display_name = auth_service.validate_display_name(body.display_name, user.username)
            changed.append("display_name")
        if body.role is not None:
            new_role = auth_service.validate_role(body.role)
            if new_role != user.role:
                if (
                    user.role == "admin"
                    and user.is_active
                    and new_role != "admin"
                    and auth_service.active_admin_count(session, exclude_id=user.id) == 0
                ):
                    raise HTTPException(
                        status_code=409,
                        detail={"code": "last_admin", "message": "至少保留一名启用中的管理员"},
                    )
                user.role = new_role
                changed.append("role")
        if body.is_active is not None and body.is_active != user.is_active:
            if not body.is_active:
                if user.id == actor.id:
                    raise HTTPException(
                        status_code=409,
                        detail={"code": "cannot_disable_self", "message": "不能停用当前登录账号"},
                    )
                if (
                    user.role == "admin"
                    and user.is_active
                    and auth_service.active_admin_count(session, exclude_id=user.id) == 0
                ):
                    raise HTTPException(
                        status_code=409,
                        detail={"code": "last_admin", "message": "至少保留一名启用中的管理员"},
                    )
            user.is_active = body.is_active
            changed.append("is_active")
        if body.password:
            auth_service.set_password(session, user, body.password)
            changed.append("password")
            if user.id == actor.id:
                token = auth_service.create_session(session, user)
                auth_service.set_session_cookie(response, token)
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail={"code": "invalid_input", "message": str(exc)}
        ) from exc

    audit.record(
        session,
        "user.update",
        object_type="user",
        object_id=user.id,
        detail={"username": user.username, "changed": changed},
    )
    session.commit()
    return user_out(user)


@router.delete("/{user_id}", status_code=204)
def delete_user(
    user_id: UUID,
    session: Session = Depends(get_session),
    actor: auth_service.Actor = Depends(_require_admin),
) -> None:
    user = _get_user(session, user_id)
    if user.id == actor.id:
        raise HTTPException(
            status_code=409,
            detail={"code": "cannot_delete_self", "message": "不能删除当前登录账号"},
        )
    if (
        user.role == "admin"
        and user.is_active
        and auth_service.active_admin_count(session, exclude_id=user.id) == 0
    ):
        raise HTTPException(
            status_code=409,
            detail={"code": "last_admin", "message": "至少保留一名启用中的管理员"},
        )
    username = user.username
    audit.record(
        session,
        "user.delete",
        object_type="user",
        object_id=user.id,
        detail={"username": username, "role": user.role},
    )
    session.delete(user)
    session.commit()