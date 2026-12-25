from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
from binascii import Error as Base64Error
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import Settings, get_settings
from .db import (AlertRow, DealAssignment, DealRow, JournalEntry, SessionLocal, SetupRow,
                 SymbolMeta, WebLoginAttempt, WebSession, WebUser)
from .service import snapshot

router = APIRouter(prefix="/api/web", tags=["web"])
SESSION_COOKIE = "snr_session"
CSRF_COOKIE = "snr_csrf"
PASSWORD_ITERATIONS = 600_000
LOGIN_ATTEMPT_LIMIT = 5
LOGIN_WINDOW = timedelta(minutes=15)
LOGIN_LOCKOUT = timedelta(minutes=15)


class LoginPayload(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class PasswordChangePayload(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=12, max_length=256)


class UserCreatePayload(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    role: Literal["admin", "trader"] = "trader"
    password: str = Field(min_length=12, max_length=256)


class UserUpdatePayload(BaseModel):
    role: Literal["admin", "trader"] | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=12, max_length=256)


class AssignmentPayload(BaseModel):
    trade_key: str = Field(min_length=1, max_length=300)
    user_id: int | None


class JournalPayload(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)
    side: Literal["buy", "sell"]
    opened_at: datetime
    closed_at: datetime | None = None
    entry_price: float = Field(gt=0)
    stop_loss: float | None = Field(default=None, gt=0)
    take_profit: float | None = Field(default=None, gt=0)
    exit_price: float | None = Field(default=None, gt=0)
    profit: float | None = None
    notes: str = Field(default="", max_length=4000)
    owner_id: int | None = None

    @field_validator("opened_at", "closed_at")
    @classmethod
    def _utc(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    @model_validator(mode="after")
    def _valid_time_order(self):
        if self.closed_at is not None and self.closed_at < self.opened_at:
            raise ValueError("closed_at must not be earlier than opened_at")
        return self


@dataclass(frozen=True)
class Principal:
    user: WebUser
    session: WebSession


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso_utc(value: datetime | None) -> str | None:
    if value is None:
        return None
    normalized = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    return normalized.isoformat().replace("+00:00", "Z")


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    if len(password) < 12 or len(password) > 256:
        raise ValueError("password must be between 12 and 256 characters")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS)
    salt_text = base64.urlsafe_b64encode(salt).decode("ascii").rstrip("=")
    digest_text = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return f"pbkdf2_sha256${PASSWORD_ITERATIONS}${salt_text}${digest_text}"


def verify_password(password: str, encoded: str) -> bool:
    parsed = _parse_password_hash(encoded)
    if parsed is None:
        return False
    rounds, salt, expected = parsed
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds)
    return hmac.compare_digest(actual, expected)


def _parse_password_hash(encoded: str) -> tuple[int, bytes, bytes] | None:
    try:
        algorithm, rounds_text, salt_text, digest_text = encoded.split("$")
        rounds = int(rounds_text)
        if algorithm != "pbkdf2_sha256" or not 100_000 <= rounds <= 1_000_000:
            return None
        salt = base64.urlsafe_b64decode(salt_text + "=" * (-len(salt_text) % 4))
        expected = base64.urlsafe_b64decode(digest_text + "=" * (-len(digest_text) % 4))
    except (Base64Error, ValueError, TypeError):
        return None
    if len(salt) != 16 or len(expected) != hashlib.sha256().digest_size:
        return None
    return rounds, salt, expected


def _valid_email(email: str) -> str:
    normalized = email.strip().lower()
    if len(normalized) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized):
        raise HTTPException(status_code=422, detail="A valid email address is required")
    return normalized


def _safe_user(user: WebUser) -> dict:
    return {"id": user.id, "email": user.email, "role": user.role, "is_active": user.is_active,
            "created_at": _iso_utc(user.created_at)}


def _get_db():
    with SessionLocal() as session:
        yield session


def _get_principal(request: Request, db: Session = Depends(_get_db)) -> Principal:
    token = request.cookies.get(SESSION_COOKIE, "")
    if not token:
        raise HTTPException(status_code=401, detail="Sign in required")
    web_session = db.get(WebSession, _token_hash(token))
    if web_session is None:
        raise HTTPException(status_code=401, detail="Sign in required")
    expires_at = web_session.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= _utc_now():
        db.delete(web_session)
        db.commit()
        raise HTTPException(status_code=401, detail="Session expired")
    user = db.get(WebUser, web_session.user_id)
    if user is None or not user.is_active:
        db.delete(web_session)
        db.commit()
        raise HTTPException(status_code=401, detail="Account is disabled")
    return Principal(user=user, session=web_session)


def _require_csrf(request: Request, principal: Principal = Depends(_get_principal)) -> Principal:
    header = request.headers.get("x-csrf-token", "")
    cookie = request.cookies.get(CSRF_COOKIE, "")
    if (not header or not cookie or not hmac.compare_digest(header, cookie)
            or not hmac.compare_digest(_token_hash(cookie), principal.session.csrf_hash)):
        raise HTTPException(status_code=403, detail="CSRF token is missing or invalid")
    return principal


def _require_admin(principal: Principal) -> None:
    if principal.user.role != "admin":
        raise HTTPException(status_code=403, detail="Administrator access required")


def _check_origin(request: Request, cfg: Settings) -> None:
    origin = request.headers.get("origin")
    if not origin:
        return
    expected = f"{request.url.scheme}://{request.url.netloc}"
    allowed = {item.strip().rstrip("/") for item in cfg.web_allowed_origins.split(",") if item.strip()}
    if origin.rstrip("/") in allowed or origin.rstrip("/") == expected:
        return
    parsed = urlsplit(origin)
    if parsed.scheme in ("http", "https") and parsed.netloc == request.url.netloc and not parsed.path:
        return
    raise HTTPException(status_code=403, detail="Request origin is not allowed")


def bootstrap_admin(cfg: Settings) -> None:
    email = cfg.web_bootstrap_admin_email.strip().lower()
    password = cfg.web_bootstrap_admin_password.get_secret_value()
    if not email and not password:
        return
    if not email or not password:
        raise RuntimeError("Set both WEB_BOOTSTRAP_ADMIN_EMAIL and WEB_BOOTSTRAP_ADMIN_PASSWORD")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or len(password) < 12:
        raise RuntimeError("Bootstrap admin email is invalid or password is shorter than 12 characters")
    with SessionLocal() as db:
        if db.scalar(select(WebUser.id).limit(1)) is not None:
            return
        db.add(WebUser(email=email, password_hash=hash_password(password), role="admin", is_active=True))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            if db.scalar(select(WebUser.id).limit(1)) is None:
                raise


def bootstrap_single_user(cfg: Settings) -> None:
    email = cfg.web_single_user_email.strip().lower()
    encoded = cfg.web_single_user_password_hash.get_secret_value().strip()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise RuntimeError("Set a valid WEB_SINGLE_USER_EMAIL")
    if _parse_password_hash(encoded) is None:
        raise RuntimeError("Set WEB_SINGLE_USER_PASSWORD_HASH to a valid PBKDF2-SHA256 password hash")

    with SessionLocal() as db:
        users = db.scalars(select(WebUser).order_by(WebUser.id)).all()
        user = next((item for item in users if item.email.strip().lower() == email), None)
        if user is None:
            if len(users) > 1:
                raise RuntimeError(
                    "WEB_SINGLE_USER_EMAIL must match an existing account when multiple web users exist"
                )
            if users:
                user = users[0]
            else:
                user = WebUser(email=email, password_hash=encoded, role="admin", is_active=True)
                db.add(user)

        credentials_changed = user.email.strip().lower() != email or user.password_hash != encoded
        user.email = email
        user.password_hash = encoded
        user.role = "admin"
        user.is_active = True
        if credentials_changed:
            db.execute(delete(WebSession).where(WebSession.user_id == user.id))

        for other in users:
            if other.id == user.id:
                continue
            other.is_active = False
            db.execute(delete(WebSession).where(WebSession.user_id == other.id))
        db.commit()


def _single_user_disabled(cfg: Settings) -> None:
    if cfg.web_auth_mode == "single_user":
        raise HTTPException(status_code=403, detail="This operation is disabled in single-user mode")


def _login_attempt_keys(request: Request, email: str) -> list[str]:
    client_ip = request.client.host if request.client else "unknown"
    return [
        hashlib.sha256(f"email:{email}".encode("utf-8")).hexdigest(),
        hashlib.sha256(f"ip:{client_ip}".encode("utf-8")).hexdigest(),
    ]


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _check_login_limit(db: Session, keys: list[str], now: datetime) -> None:
    attempts = db.scalars(select(WebLoginAttempt).where(WebLoginAttempt.key.in_(keys))).all()
    for attempt in attempts:
        blocked_until = attempt.blocked_until
        if blocked_until is not None and _as_utc(blocked_until) > now:
            retry_after = max(1, int((_as_utc(blocked_until) - now).total_seconds()))
            raise HTTPException(
                status_code=429,
                detail="Too many sign-in attempts. Try again later.",
                headers={"Retry-After": str(retry_after)},
            )


def _record_login_failure(db: Session, keys: list[str], now: datetime) -> None:
    db.execute(delete(WebLoginAttempt).where(WebLoginAttempt.updated_at < now - timedelta(days=1)))
    attempts = {row.key: row for row in db.scalars(
        select(WebLoginAttempt).where(WebLoginAttempt.key.in_(keys)).with_for_update()
    )}
    for key in keys:
        attempt = attempts.get(key)
        if attempt is None:
            attempt = WebLoginAttempt(key=key, failed_attempts=0, window_started_at=now, updated_at=now)
            db.add(attempt)
            attempts[key] = attempt
        if now - _as_utc(attempt.window_started_at) >= LOGIN_WINDOW:
            attempt.failed_attempts = 0
            attempt.window_started_at = now
            attempt.blocked_until = None
        attempt.failed_attempts += 1
        attempt.updated_at = now
        if attempt.failed_attempts >= LOGIN_ATTEMPT_LIMIT:
            attempt.blocked_until = now + LOGIN_LOCKOUT
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=429, detail="Too many sign-in attempts. Try again later.")


@router.post("/login")
def login(payload: LoginPayload, request: Request, response: Response,
          db: Session = Depends(_get_db), cfg: Settings = Depends(get_settings)):
    _check_origin(request, cfg)
    email = _valid_email(payload.email)
    now = _utc_now()
    attempt_keys = _login_attempt_keys(request, email)
    _check_login_limit(db, attempt_keys, now)
    if cfg.web_auth_mode == "single_user":
        configured_email = cfg.web_single_user_email.strip().lower()
        user = db.scalar(select(WebUser).where(func.lower(WebUser.email) == configured_email))
        password_valid = verify_password(payload.password, cfg.web_single_user_password_hash.get_secret_value())
        identity_valid = hmac.compare_digest(email, configured_email)
        valid = identity_valid and password_valid and user is not None and user.is_active
    else:
        user = db.scalar(select(WebUser).where(WebUser.email == email))
        password_valid = verify_password(payload.password, user.password_hash) if user else False
        valid = user is not None and user.is_active and password_valid
    if not valid or user is None:
        _record_login_failure(db, attempt_keys, now)
        raise HTTPException(status_code=401, detail="Invalid email or password")
    db.execute(delete(WebSession).where(WebSession.expires_at < now))
    db.execute(delete(WebLoginAttempt).where(WebLoginAttempt.key.in_(attempt_keys)))
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    ttl = max(1, cfg.web_session_ttl_hours * 3600)
    db.add(WebSession(token_hash=_token_hash(token), csrf_hash=_token_hash(csrf), user_id=user.id,
                      expires_at=now + timedelta(seconds=ttl)))
    db.commit()
    response.set_cookie(SESSION_COOKIE, token, max_age=ttl, httponly=True, secure=cfg.web_cookie_secure,
                        samesite="lax", path="/")
    response.set_cookie(CSRF_COOKIE, csrf, max_age=ttl, httponly=False, secure=cfg.web_cookie_secure,
                        samesite="lax", path="/")
    return {"user": _safe_user(user)}


@router.get("/session")
def get_session(request: Request, response: Response, db: Session = Depends(_get_db),
                cfg: Settings = Depends(get_settings)):
    token = request.cookies.get(SESSION_COOKIE, "")
    if not token:
        return {"user": None, "csrf_token": None}
    web_session = db.get(WebSession, _token_hash(token))
    if web_session is None:
        response.delete_cookie(SESSION_COOKIE, path="/")
        response.delete_cookie(CSRF_COOKIE, path="/")
        return {"user": None, "csrf_token": None}
    expires_at = web_session.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    user = db.get(WebUser, web_session.user_id)
    if expires_at <= _utc_now() or user is None or not user.is_active:
        db.delete(web_session)
        db.commit()
        response.delete_cookie(SESSION_COOKIE, path="/")
        response.delete_cookie(CSRF_COOKIE, path="/")
        return {"user": None, "csrf_token": None}
    csrf = request.cookies.get(CSRF_COOKIE, "")
    if not csrf or not hmac.compare_digest(_token_hash(csrf), web_session.csrf_hash):
        csrf = secrets.token_urlsafe(32)
        web_session.csrf_hash = _token_hash(csrf)
        db.commit()
        ttl = max(1, cfg.web_session_ttl_hours * 3600)
        response.set_cookie(CSRF_COOKIE, csrf, max_age=ttl, httponly=False, secure=cfg.web_cookie_secure,
                            samesite="lax", path="/")
    return {"user": _safe_user(user), "csrf_token": csrf}


@router.post("/logout")
def logout(response: Response, principal: Principal = Depends(_require_csrf),
           db: Session = Depends(_get_db)):
    db.delete(principal.session)
    db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")
    return {"ok": True}


@router.post("/password")
def change_password(payload: PasswordChangePayload, principal: Principal = Depends(_require_csrf),
                    db: Session = Depends(_get_db), cfg: Settings = Depends(get_settings)):
    _single_user_disabled(cfg)
    if not verify_password(payload.current_password, principal.user.password_hash):
        raise HTTPException(status_code=401, detail="Current password is incorrect")
    principal.user.password_hash = hash_password(payload.new_password)
    db.execute(delete(WebSession).where(
        WebSession.user_id == principal.user.id,
        WebSession.token_hash != principal.session.token_hash,
    ))
    db.commit()
    return {"ok": True}


@router.get("/symbols")
def web_symbols(_principal: Principal = Depends(_get_principal), db: Session = Depends(_get_db)):
    return [{"symbol": row.symbol, "pip": row.pip, "digits": row.digits, "utc_offset": row.utc_offset,
             "last_live_received_at": _iso_utc(row.last_live_received_at)}
            for row in db.scalars(select(SymbolMeta).order_by(SymbolMeta.symbol))]


@router.get("/state/{symbol}")
def web_state(symbol: str, _principal: Principal = Depends(_get_principal),
              db: Session = Depends(_get_db), cfg: Settings = Depends(get_settings)):
    if db.get(SymbolMeta, symbol) is None:
        raise HTTPException(status_code=404, detail="Unknown symbol")
    return snapshot(db, symbol, cfg)


@router.get("/setups")
def web_setups(symbol: str | None = None, limit: int = 50,
               _principal: Principal = Depends(_get_principal), db: Session = Depends(_get_db)):
    query = select(SetupRow).order_by(SetupRow.id.desc()).limit(min(max(limit, 1), 500))
    if symbol:
        query = query.where(SetupRow.symbol == symbol)
    return [{"id": row.id, "symbol": row.symbol, "side": row.side, "entry": row.entry, "sl": row.sl,
             "tp": row.tp, "rr": row.rr, "status": row.status, "sl_stage": row.sl_stage,
             "grade": row.grade, "detail": json.loads(row.detail)} for row in db.scalars(query)]


@router.get("/alerts")
def web_alerts(limit: int = 30, _principal: Principal = Depends(_get_principal),
               db: Session = Depends(_get_db)):
    query = (select(AlertRow).where(AlertRow.kind.in_(("storyline", "setup", "brief", "killzone")))
             .order_by(AlertRow.id.desc()).limit(min(max(limit, 1), 100)))
    return [{"id": row.id, "kind": row.kind, "symbol": row.symbol, "title": row.title,
             "body": row.body, "created_at": _iso_utc(row.created_at)} for row in db.scalars(query)]


def _trade_key(deal: DealRow) -> str:
    if deal.position_id:
        return f"{deal.symbol}:position:{deal.position_id}"
    return f"{deal.symbol}:ticket:{deal.ticket}"


def _deal_groups(db: Session) -> list[dict]:
    rows = db.scalars(select(DealRow).order_by(DealRow.t, DealRow.ticket)).all()
    assignments = {row.trade_key: row for row in db.scalars(select(DealAssignment))}
    grouped: dict[str, list[DealRow]] = {}
    for row in rows:
        grouped.setdefault(_trade_key(row), []).append(row)
    result = []
    for trade_key, deals in grouped.items():
        entries = [row for row in deals if row.entry == "in"]
        exits = [row for row in deals if row.entry in ("out", "inout")]
        entry_volume = sum(row.volume for row in entries)
        exit_volume = sum(row.volume for row in exits)
        is_closed = bool(entries) and bool(exits) and exit_volume + 1e-8 >= entry_volume
        opening = next((row for row in entries if row.type in ("buy", "sell")), None)
        last_exit = exits[-1] if exits else None
        assignment = assignments.get(trade_key)
        result.append({
            "trade_key": trade_key,
            "symbol": deals[0].symbol,
            "side": opening.type if opening else ("buy" if last_exit and last_exit.type == "sell" else "sell"),
            "status": "closed" if is_closed else "open" if entries else "unknown",
            "opened_at": min((row.t for row in entries), default=None),
            "closed_at": max((row.t for row in exits), default=None) if is_closed else None,
            "volume": entry_volume,
            "net_profit": round(sum(row.profit for row in deals), 2),
            "deal_count": len(deals),
            "assigned_user_id": assignment.user_id if assignment else None,
            "assigned_by": assignment.assigned_by if assignment else None,
        })
    return sorted(result, key=lambda row: (row["opened_at"] is None,
                                          -(row["opened_at"] or 0), row["trade_key"]))


@router.get("/deals")
def web_deals(principal: Principal = Depends(_get_principal), db: Session = Depends(_get_db)):
    groups = _deal_groups(db)
    if principal.user.role == "admin":
        return groups
    return [group for group in groups if group["assigned_user_id"] == principal.user.id]


@router.get("/users")
def list_users(principal: Principal = Depends(_get_principal), db: Session = Depends(_get_db),
               cfg: Settings = Depends(get_settings)):
    if cfg.web_auth_mode == "single_user":
        return [_safe_user(principal.user)]
    _require_admin(principal)
    return [_safe_user(user) for user in db.scalars(select(WebUser).order_by(WebUser.email))]


@router.post("/users", status_code=201)
def create_user(payload: UserCreatePayload, principal: Principal = Depends(_require_csrf),
                db: Session = Depends(_get_db), cfg: Settings = Depends(get_settings)):
    _single_user_disabled(cfg)
    _require_admin(principal)
    user = WebUser(email=_valid_email(payload.email), password_hash=hash_password(payload.password),
                   role=payload.role, is_active=True)
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="An account with that email already exists")
    db.refresh(user)
    return _safe_user(user)


@router.patch("/users/{user_id}")
def update_user(user_id: int, payload: UserUpdatePayload,
                principal: Principal = Depends(_require_csrf), db: Session = Depends(_get_db),
                cfg: Settings = Depends(get_settings)):
    _single_user_disabled(cfg)
    _require_admin(principal)
    user = db.get(WebUser, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    if not payload.model_fields_set:
        raise HTTPException(status_code=422, detail="Provide at least one field to update")
    new_role = payload.role if payload.role is not None else user.role
    new_active = payload.is_active if payload.is_active is not None else user.is_active
    if user.role == "admin" and user.is_active and (new_role != "admin" or not new_active):
        active_admins = db.scalar(select(func.count()).select_from(WebUser).where(
            WebUser.role == "admin", WebUser.is_active.is_(True))) or 0
        if active_admins <= 1:
            raise HTTPException(status_code=409, detail="The last active administrator cannot be disabled or demoted")
    user.role, user.is_active = new_role, new_active
    if payload.password is not None:
        user.password_hash = hash_password(payload.password)
        db.execute(delete(WebSession).where(
            WebSession.user_id == user.id,
            WebSession.token_hash != principal.session.token_hash,
        ))
    db.commit()
    db.refresh(user)
    return _safe_user(user)


@router.post("/deals/assignment")
def assign_deal(payload: AssignmentPayload, principal: Principal = Depends(_require_csrf),
                db: Session = Depends(_get_db), cfg: Settings = Depends(get_settings)):
    _single_user_disabled(cfg)
    _require_admin(principal)
    trade_keys = {_trade_key(deal) for deal in db.scalars(select(DealRow))}
    if payload.trade_key not in trade_keys:
        raise HTTPException(status_code=404, detail="Imported trade not found")
    assignment = db.get(DealAssignment, payload.trade_key)
    if payload.user_id is None:
        if assignment is not None:
            db.delete(assignment)
            db.commit()
        return {"trade_key": payload.trade_key, "user_id": None}
    user = db.get(WebUser, payload.user_id)
    if user is None or not user.is_active or user.role != "trader":
        raise HTTPException(status_code=422, detail="Assignments require an active trader account")
    if assignment is None:
        assignment = DealAssignment(trade_key=payload.trade_key, user_id=user.id,
                                    assigned_by=principal.user.id)
        db.add(assignment)
    else:
        assignment.user_id, assignment.assigned_by, assignment.updated_at = user.id, principal.user.id, _utc_now()
    db.commit()
    return {"trade_key": payload.trade_key, "user_id": user.id}


def _journal_json(row: JournalEntry, owner: WebUser | None = None) -> dict:
    return {
        "id": row.id, "owner_id": row.owner_id, "owner_email": owner.email if owner else None,
        "symbol": row.symbol, "side": row.side, "opened_at": _iso_utc(row.opened_at),
        "closed_at": _iso_utc(row.closed_at),
        "entry_price": row.entry_price, "stop_loss": row.stop_loss, "take_profit": row.take_profit,
        "exit_price": row.exit_price, "profit": row.profit, "notes": row.notes,
        "created_at": _iso_utc(row.created_at),
    }


@router.get("/journal")
def list_journal(principal: Principal = Depends(_get_principal), db: Session = Depends(_get_db)):
    query = select(JournalEntry).order_by(JournalEntry.opened_at.desc(), JournalEntry.id.desc())
    if principal.user.role != "admin":
        query = query.where(JournalEntry.owner_id == principal.user.id)
    rows = db.scalars(query).all()
    if principal.user.role != "admin":
        return [_journal_json(row) for row in rows]
    owners = {user.id: user for user in db.scalars(select(WebUser))}
    return [_journal_json(row, owners.get(row.owner_id)) for row in rows]


@router.post("/journal", status_code=201)
def create_journal(payload: JournalPayload, principal: Principal = Depends(_require_csrf),
                   db: Session = Depends(_get_db), cfg: Settings = Depends(get_settings)):
    if cfg.web_auth_mode == "single_user" and payload.owner_id not in (None, principal.user.id):
        raise HTTPException(status_code=403, detail="Journal entries belong to the signed-in account")
    if payload.owner_id is not None and principal.user.role != "admin":
        raise HTTPException(status_code=403, detail="Journal entries belong to their author")
    owner_id = payload.owner_id if principal.user.role == "admin" and payload.owner_id is not None \
        else principal.user.id
    if db.get(WebUser, owner_id) is None:
        raise HTTPException(status_code=404, detail="Journal owner not found")
    row = JournalEntry(owner_id=owner_id, **payload.model_dump(exclude={"owner_id"}))
    db.add(row)
    db.commit()
    db.refresh(row)
    owner = db.get(WebUser, owner_id) if principal.user.role == "admin" else None
    return _journal_json(row, owner)


@router.put("/journal/{entry_id}")
def update_journal(entry_id: int, payload: JournalPayload,
                   principal: Principal = Depends(_require_csrf), db: Session = Depends(_get_db),
                   cfg: Settings = Depends(get_settings)):
    row = db.get(JournalEntry, entry_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Journal entry not found")
    if cfg.web_auth_mode == "single_user" and payload.owner_id not in (None, principal.user.id):
        raise HTTPException(status_code=403, detail="Journal entries belong to the signed-in account")
    if row.owner_id != principal.user.id and principal.user.role != "admin":
        raise HTTPException(status_code=403, detail="Journal entries belong to their author")
    if principal.user.role == "admin" and payload.owner_id is not None:
        if db.get(WebUser, payload.owner_id) is None:
            raise HTTPException(status_code=404, detail="Journal owner not found")
        row.owner_id = payload.owner_id
    for field, value in payload.model_dump(exclude={"owner_id"}).items():
        setattr(row, field, value)
    db.commit()
    db.refresh(row)
    owner = db.get(WebUser, row.owner_id) if principal.user.role == "admin" else None
    return _journal_json(row, owner)


@router.delete("/journal/{entry_id}", status_code=204)
def delete_journal(entry_id: int, principal: Principal = Depends(_require_csrf),
                   db: Session = Depends(_get_db)):
    row = db.get(JournalEntry, entry_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Journal entry not found")
    if row.owner_id != principal.user.id and principal.user.role != "admin":
        raise HTTPException(status_code=403, detail="Journal entries belong to their author")
    db.delete(row)
    db.commit()
    return Response(status_code=204)
