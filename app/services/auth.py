"""本地多用户：密码哈希、会话、当前请求用户与项目可见性判断。"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from contextvars import ContextVar, Token
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from app.config import get_settings
from app.core.models import Tender, User, UserSession

ROLES = ("admin", "editor", "viewer")
ROLE_LABELS = {"admin": "管理员", "editor": "编辑者", "viewer": "只读访客"}

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{2,32}$")
PASSWORD_ITERATIONS = 210_000
_PBKDF2_PREFIX = "pbkdf2_sha256"


@dataclass(frozen=True)
class Actor:
    id: UUID | None
    username: str
    display_name: str
    role: str

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def is_viewer(self) -> bool:
        return self.role == "viewer"


_actor_var: ContextVar[Actor | None] = ContextVar("zhibiao_actor", default=None)


def current_actor() -> Actor | None:
    return _actor_var.get()


def set_actor(actor: Actor | None) -> Token[Actor | None]:
    return _actor_var.set(actor)


def reset_actor(token: Token[Actor | None]) -> None:
    _actor_var.reset(token)


def actor_from_user(user: User) -> Actor:
    return Actor(
        id=user.id,
        username=user.username,
        display_name=user.display_name or user.username,
        role=user.role,
    )


# ---- 密码 -----------------------------------------------------------------


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS)
    return f"{_PBKDF2_PREFIX}${PASSWORD_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        prefix, iterations_raw, salt_hex, digest_hex = (encoded or "").split("$", 3)
        if prefix != _PBKDF2_PREFIX:
            return False
        iterations = int(iterations_raw)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except (ValueError, TypeError):
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected)


def validate_username(username: str) -> str:
    name = (username or "").strip()
    if not USERNAME_RE.match(name):
        raise ValueError("用户名需为 2–32 位字母、数字、下划线、点或短横线")
    return name.lower()


def validate_password(password: str) -> str:
    value = password or ""
    if len(value) < 8:
        raise ValueError("密码至少 8 位")
    if len(value) > 128:
        raise ValueError("密码不能超过 128 位")
    return value


def validate_display_name(display_name: str | None, fallback: str) -> str:
    value = (display_name or "").strip() or fallback
    if len(value) > 60:
        raise ValueError("显示名称不能超过 60 字")
    return value


def validate_role(role: str) -> str:
    value = (role or "").strip().lower()
    if value not in ROLES:
        raise ValueError(f"角色只能是 {' / '.join(ROLES)}")
    return value


# ---- 用户管理 -------------------------------------------------------------


def user_count(session: DbSession) -> int:
    return int(session.scalar(select(func.count(User.id))) or 0)


def get_user_by_username(session: DbSession, username: str) -> User | None:
    return session.scalar(select(User).where(User.username == (username or "").strip().lower()))


def create_user(
    session: DbSession,
    *,
    username: str,
    password: str,
    display_name: str | None = None,
    role: str = "editor",
) -> User:
    name = validate_username(username)
    pwd = validate_password(password)
    role_value = validate_role(role)
    if get_user_by_username(session, name) is not None:
        raise ValueError("用户名已存在")
    user = User(
        username=name,
        password_hash=hash_password(pwd),
        display_name=validate_display_name(display_name, name),
        role=role_value,
        is_active=True,
    )
    session.add(user)
    session.flush()
    return user


def set_password(session: DbSession, user: User, password: str) -> None:
    user.password_hash = hash_password(validate_password(password))
    # 改密后旧会话全部失效，避免旧 cookie 继续可用。
    for row in session.scalars(
        select(UserSession).where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
    ).all():
        row.revoked_at = datetime.now(timezone.utc)


def active_admin_count(session: DbSession, exclude_id: UUID | None = None) -> int:
    stmt = select(func.count(User.id)).where(User.role == "admin", User.is_active.is_(True))
    if exclude_id is not None:
        stmt = stmt.where(User.id != exclude_id)
    return int(session.scalar(stmt) or 0)


def authenticate(session: DbSession, username: str, password: str) -> User | None:
    user = get_user_by_username(session, username)
    if user is None or not user.is_active:
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user


# ---- 会话 -----------------------------------------------------------------


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(session: DbSession, user: User) -> str:
    """生成随机 token，库里只存 hash；调用方负责 commit 与写 cookie。"""
    cfg = get_settings()
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    session.add(
        UserSession(
            user_id=user.id,
            token_hash=_token_hash(token),
            created_at=now,
            expires_at=now + timedelta(hours=cfg.session_ttl_hours),
        )
    )
    user.last_login_at = now
    session.flush()
    return token


def resolve_session(session: DbSession, token: str | None) -> tuple[UserSession, User] | None:
    if not token:
        return None
    row = session.scalar(
        select(UserSession).where(UserSession.token_hash == _token_hash(token))
    )
    if row is None or row.revoked_at is not None:
        return None
    now = datetime.now(timezone.utc)
    expires = row.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires <= now:
        return None
    user = session.get(User, row.user_id)
    if user is None or not user.is_active:
        return None
    return row, user


def revoke_session(session: DbSession, token: str | None) -> None:
    if not token:
        return
    row = session.scalar(
        select(UserSession).where(UserSession.token_hash == _token_hash(token))
    )
    if row is not None and row.revoked_at is None:
        row.revoked_at = datetime.now(timezone.utc)


def set_session_cookie(response, token: str) -> None:
    cfg = get_settings()
    response.set_cookie(
        key=cfg.session_cookie_name,
        value=token,
        max_age=cfg.session_ttl_hours * 3600,
        httponly=True,
        samesite="lax",
        secure=cfg.cookie_secure,
        path="/",
    )


def clear_session_cookie(response) -> None:
    cfg = get_settings()
    response.delete_cookie(key=cfg.session_cookie_name, path="/", samesite="lax")


# ---- 项目归属 / 角色边界 ---------------------------------------------------


def can_access_tender(actor: Actor | None, tender: Tender) -> bool:
    """admin/viewer 可见全部；editor 仅自己的项目与历史未归属项目。"""
    if actor is None or actor.role in ("admin", "viewer"):
        return True
    if tender.owner_id is None:
        return True
    return tender.owner_id == actor.id


def visible_tender_filter(actor: Actor | None):
    """供列表查询使用的 SQL 条件；None 表示不过滤。"""
    if actor is None or actor.role in ("admin", "viewer") or actor.id is None:
        return None
    return (Tender.owner_id == actor.id) | (Tender.owner_id.is_(None))


def can_write(actor: Actor | None) -> bool:
    if actor is None:
        return True  # CLI / worker 无请求上下文
    return actor.role in ("admin", "editor")