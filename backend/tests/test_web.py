import secrets
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from app.config import Settings, get_settings
from app.db import Base, DealRow, SessionLocal, SymbolMeta, WebUser, engine
from app.main import app
from app.web import bootstrap_admin, bootstrap_single_user, hash_password, verify_password

TEST_PASSWORDS = {}


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    with TestClient(app) as test_client:
        yield test_client


def add_user(email, role, password=None):
    password = password or secrets.token_urlsafe(20)
    TEST_PASSWORDS[email] = password
    with SessionLocal() as db:
        user = WebUser(email=email, role=role, password_hash=hash_password(password), is_active=True)
        db.add(user)
        db.commit()
        db.refresh(user)
        return user.id


def sign_in(client, email, password=None):
    password = password or TEST_PASSWORDS[email]
    response = client.post("/api/web/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return client.get("/api/web/session").json()


def test_bootstrap_admin_hashes_secret_and_only_runs_for_empty_user_table(client):
    bootstrap_password = secrets.token_urlsafe(20)
    cfg = Settings(_env_file=None, web_bootstrap_admin_email="owner@example.com",
                   web_bootstrap_admin_password=SecretStr(bootstrap_password))
    bootstrap_admin(cfg)
    bootstrap_admin(Settings(_env_file=None, web_bootstrap_admin_email="other@example.com",
                             web_bootstrap_admin_password=SecretStr(secrets.token_urlsafe(20))))
    with SessionLocal() as db:
        users = db.scalars(select(WebUser)).all()
        assert len(users) == 1
        assert users[0].email == "owner@example.com"
        assert users[0].role == "admin"
        assert users[0].password_hash != bootstrap_password
        assert verify_password(bootstrap_password, users[0].password_hash)


def test_web_login_uses_http_only_session_and_csrf_cookie(client):
    add_user("trader@example.com", "trader")
    assert client.get("/api/web/session").json()["user"] is None

    response = client.post("/api/web/login", json={"email": "trader@example.com",
                                                   "password": TEST_PASSWORDS["trader@example.com"]})
    assert response.status_code == 200
    session = client.get("/api/web/session").json()
    assert session["user"]["role"] == "trader"
    assert session["csrf_token"]
    assert any("snr_session=" in cookie and "httponly" in cookie.lower()
               for cookie in response.headers.get_list("set-cookie"))

    logout = client.post("/api/web/logout", headers={"X-CSRF-Token": session["csrf_token"]})
    assert logout.status_code == 200
    assert client.get("/api/web/session").json()["user"] is None


def test_traders_only_see_assigned_deals_and_own_journal(client):
    add_user("admin@example.com", "admin")
    trader_id = add_user("trader@example.com", "trader")
    add_user("friend@example.com", "trader")
    with SessionLocal() as db:
        db.add_all([
            DealRow(ticket=100, t=1_700_000_000, symbol="XAUUSD", type="buy", entry="in",
                    volume=0.1, price=2000, profit=0, position_id=777),
            DealRow(ticket=101, t=1_700_000_100, symbol="XAUUSD", type="sell", entry="out",
                    volume=0.1, price=2010, profit=10, position_id=777),
            DealRow(ticket=200, t=1_700_000_200, symbol="EURUSD", type="sell", entry="in",
                    volume=0.2, price=1.1, profit=0, position_id=888),
            DealRow(ticket=300, t=1_700_000_300, symbol="GBPUSD", type="sell", entry="out",
                    volume=0.2, price=1.25, profit=-3, position_id=999),
        ])
        db.commit()

    admin = sign_in(client, "admin@example.com")
    all_deals = client.get("/api/web/deals").json()
    assert len(all_deals) == 3
    assert next(deal for deal in all_deals if deal["trade_key"] == "GBPUSD:position:999")["status"] == "unknown"
    assigned = client.post("/api/web/deals/assignment",
                           json={"trade_key": "XAUUSD:position:777", "user_id": trader_id},
                           headers={"X-CSRF-Token": admin["csrf_token"]})
    assert assigned.status_code == 200

    trader = sign_in(client, "trader@example.com")
    visible_deals = client.get("/api/web/deals").json()
    assert [item["trade_key"] for item in visible_deals] == ["XAUUSD:position:777"]
    assert visible_deals[0]["net_profit"] == 10

    entry = client.post("/api/web/journal", headers={"X-CSRF-Token": trader["csrf_token"]}, json={
        "symbol": "XAUUSD", "side": "buy", "opened_at": "2026-01-01T10:00:00Z",
        "entry_price": 2000, "stop_loss": 1990, "take_profit": 2020, "profit": 12.5,
        "notes": "User-entered result",
    })
    assert entry.status_code == 201, entry.text
    entry_id = entry.json()["id"]
    assert entry.json()["opened_at"] == "2026-01-01T10:00:00Z"

    friend = sign_in(client, "friend@example.com")
    assert client.get("/api/web/deals").json() == []
    assert client.get("/api/web/journal").json() == []
    assert client.get("/api/web/users").status_code == 403
    denied_update = client.put(f"/api/web/journal/{entry_id}",
                               headers={"X-CSRF-Token": friend["csrf_token"]}, json={
        "symbol": "XAUUSD", "side": "buy", "opened_at": "2026-01-01T10:00:00Z",
        "entry_price": 2000, "notes": "Attempt to edit another user's entry",
    })
    assert denied_update.status_code == 403


def test_only_admin_can_create_web_accounts(client):
    add_user("admin@example.com", "admin")
    admin = sign_in(client, "admin@example.com")
    initial_password = secrets.token_urlsafe(20)
    created = client.post("/api/web/users", headers={"X-CSRF-Token": admin["csrf_token"]}, json={
        "email": "new-trader@example.com", "role": "trader", "password": initial_password,
    })
    assert created.status_code == 201, created.text
    assert created.json()["role"] == "trader"
    assert "password_hash" not in created.json()
    assert client.post("/api/web/login", json={"email": "new-trader@example.com",
                                               "password": initial_password}).status_code == 200


def test_password_change_requires_csrf_and_invalidates_old_password(client):
    add_user("trader@example.com", "trader")
    session = sign_in(client, "trader@example.com")
    old_password = TEST_PASSWORDS["trader@example.com"]
    new_password = secrets.token_urlsafe(20)
    body = {"current_password": old_password, "new_password": new_password}
    assert client.post("/api/web/password", json=body).status_code == 403
    assert client.post("/api/web/password", json={**body, "current_password": "incorrect"},
                       headers={"X-CSRF-Token": session["csrf_token"]}).status_code == 401
    changed = client.post("/api/web/password", json=body,
                          headers={"X-CSRF-Token": session["csrf_token"]})
    assert changed.status_code == 200
    assert client.post("/api/web/login", json={"email": "trader@example.com",
                                               "password": old_password}).status_code == 401
    assert client.post("/api/web/login", json={"email": "trader@example.com",
                                               "password": new_password}).status_code == 200


def test_web_rejects_bad_password_and_cross_origin_login(client):
    add_user("trader@example.com", "trader")
    bad_password = client.post("/api/web/login", json={"email": "trader@example.com",
                                                       "password": secrets.token_urlsafe(20)})
    assert bad_password.status_code == 401
    cross_origin = client.post("/api/web/login", headers={"Origin": "https://attacker.example"},
                               json={"email": "trader@example.com",
                                     "password": TEST_PASSWORDS["trader@example.com"]})
    assert cross_origin.status_code == 403


def test_secure_cookie_and_https_origin_work_behind_reverse_proxy(client):
    add_user("trader@example.com", "trader")
    cfg = Settings(_env_file=None, web_auth_mode="multi_user", web_cookie_secure=True)
    app.dependency_overrides[get_settings] = lambda: cfg
    try:
        response = client.post(
            "/api/web/login",
            headers={"Origin": "https://testserver"},
            json={"email": "trader@example.com", "password": TEST_PASSWORDS["trader@example.com"]},
        )
        assert response.status_code == 200
        cookie = ";".join(response.headers.get_list("set-cookie")).lower()
        assert "snr_session=" in cookie and "httponly" in cookie
        assert "secure" in cookie and "samesite=lax" in cookie
    finally:
        app.dependency_overrides.pop(get_settings, None)


def test_login_rate_limit_blocks_after_five_failed_attempts(client):
    add_user("trader@example.com", "trader")
    for _ in range(5):
        response = client.post("/api/web/login", json={
            "email": "trader@example.com", "password": "incorrect-password",
        })
        assert response.status_code == 401

    blocked = client.post("/api/web/login", json={
        "email": "trader@example.com", "password": TEST_PASSWORDS["trader@example.com"],
    })
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0


def test_single_user_mode_uses_environment_hash_and_disables_account_management(client):
    owner_password = secrets.token_urlsafe(20)
    add_user("owner@example.com", "trader")
    add_user("legacy@example.com", "trader")
    cfg = Settings(
        _env_file=None,
        web_auth_mode="single_user",
        web_single_user_email="owner@example.com",
        web_single_user_password_hash=SecretStr(hash_password(owner_password)),
    )
    bootstrap_single_user(cfg)
    app.dependency_overrides[get_settings] = lambda: cfg
    try:
        signed_in = client.post("/api/web/login", json={
            "email": "owner@example.com", "password": owner_password,
        })
        assert signed_in.status_code == 200
        session = client.get("/api/web/session").json()

        legacy_login = client.post("/api/web/login", json={
            "email": "legacy@example.com", "password": TEST_PASSWORDS["legacy@example.com"],
        })
        assert legacy_login.status_code == 401
        assert [user["email"] for user in client.get("/api/web/users").json()] == ["owner@example.com"]

        headers = {"X-CSRF-Token": session["csrf_token"]}
        created = client.post("/api/web/users", headers=headers, json={
            "email": "new@example.com", "role": "trader", "password": secrets.token_urlsafe(20),
        })
        assert created.status_code == 403
        changed = client.post("/api/web/password", headers=headers, json={
            "current_password": owner_password, "new_password": secrets.token_urlsafe(20),
        })
        assert changed.status_code == 403
    finally:
        app.dependency_overrides.pop(get_settings, None)


def test_symbol_receipt_timestamp_is_explicit_utc(client):
    add_user("owner@example.com", "admin")
    expected = datetime(2026, 6, 1, 12, 30, tzinfo=timezone.utc)
    with SessionLocal() as db:
        db.add(SymbolMeta(symbol="EURUSD", point=0.00001, digits=5, pip=0.0001,
                          utc_offset=7200, updated_at=expected, last_live_received_at=expected))
        db.commit()

    sign_in(client, "owner@example.com")
    symbols = client.get("/api/web/symbols").json()
    assert symbols == [{
        "symbol": "EURUSD",
        "pip": 0.0001,
        "digits": 5,
        "utc_offset": 7200,
        "last_live_received_at": "2026-06-01T12:30:00Z",
    }]
