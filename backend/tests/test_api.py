import random
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import notify
from app.config import Settings
from app.db import (AlertDeliveryRow, AlertRow, AlertRuleRow, Base, DealRow, QuoteRow,
                    SessionLocal, SetupRow, SymbolMeta, WebUser, engine)
from app.alert_rules import trigger_rules
from app.deliveries import deliver_due
from app.engine.types import Bar
from app.main import app
from app.messages import storyline_msg
from app.service import _apply_storyline_target, _update_setups
from conftest import reset_database

H = 3600
SECS = {"H1": H, "H4": 4 * H, "D1": 86400, "W1": 7 * 86400, "MN1": 30 * 86400}
KEY = {"X-API-Key": "testkey"}


def series(tf, n, seed=1):
    rnd = random.Random(seed + len(tf))
    price, out = 2000.0, []
    t0 = 86400 * 400
    for k in range(n):
        o = price
        c = o + rnd.uniform(-6, 6)
        out.append([t0 + k * SECS[tf], o, max(o, c) + rnd.uniform(0, 2), min(o, c) - rnd.uniform(0, 2), c, 100])
        price = c
    return out


@pytest.fixture()
def client(monkeypatch):
    reset_database()
    sent = []
    monkeypatch.setattr(notify, "send_email", lambda cfg, s, b: sent.append(("email", s)) or True)
    monkeypatch.setattr(notify, "send_sms", lambda cfg, t: sent.append(("sms", t)) or True)
    monkeypatch.setattr(notify, "configured", lambda cfg, channel: True)
    with TestClient(app) as c:
        c.sent = sent
        yield c


def post_bars(c, tf, bars, **kw):
    body = {"symbol": "XAUUSD", "tf": tf, "point": 0.01, "digits": 2, "server_utc_offset": 7200, "bars": bars}
    body.update(kw)
    return c.post("/api/ingest/bars", json=body, headers=KEY)


def test_auth_required(client):
    assert client.post("/api/ingest/bars", json={}).status_code in (401, 422)
    r = client.get("/api/symbols", headers={"X-API-Key": "nope"})
    assert r.status_code == 401


def test_killzone_reminders_are_disabled_by_default():
    assert Settings(_env_file=None).killzone_reminders is False


def test_backfill_then_live_flow(client):
    for tf, n in (("H1", 600), ("H4", 400), ("D1", 300), ("W1", 120), ("MN1", 40)):
        r = post_bars(client, tf, series(tf, n), backfill=True)
        assert r.status_code == 200, r.text
    with SessionLocal() as session:
        assert session.get(SymbolMeta, "XAUUSD").last_live_received_at is None
    assert client.sent == []                       # history never alerts
    snap = client.get("/api/state/XAUUSD", headers=KEY).json()
    assert set(snap["storylines"]) == {"MN1", "W1", "D1"} and snap["guidance"]
    assert "recent_bias" in snap and "price_direction" in snap
    # idempotent re-send
    assert post_bars(client, "H1", series("H1", 50), backfill=True).json()["stored"] == 50
    # a live D1 bar -> daily briefing goes out by email (and SMS only for configured kinds)
    last = series("D1", 301)[-1]
    r = post_bars(client, "D1", [last])
    assert r.status_code == 200 and r.json()["analysed"]
    with SessionLocal() as session:
        assert session.get(SymbolMeta, "XAUUSD").last_live_received_at is not None
    assert any(k == "email" and "briefing" in s for k, s in client.sent)
    n = len(client.sent)
    post_bars(client, "D1", [last])                # same bar again -> deduped
    assert len(client.sent) == n
    dbg = client.get("/api/debug/setup/XAUUSD", headers=KEY).json()
    assert "checks" in dbg


def test_deal_warnings(client):
    deals = [{"ticket": 1000 + i, "time": 86400 * 500 + i * 60, "symbol": "XAUUSD", "type": "buy",
              "entry": e, "profit": p} for i, (e, p) in enumerate([("in", 0), ("out", -10), ("in", 0), ("out", -10),
                                                                    ("in", 0), ("out", -10)])]
    r = client.post("/api/ingest/deals", headers=KEY,
                    json={"server_time": 86400 * 500 + 3600, "server_utc_offset": 0, "deals": deals})
    assert r.status_code == 200
    titles = [s for k, s in client.sent if k == "email"]
    assert any("Trade limit" in t for t in titles) and any("losses in a row" in t for t in titles)


def test_quote_ingest_validates_prices_and_does_not_rewind_observed_quote(client):
    payload = {
        "server_time": 1_700_000_100,
        "server_utc_offset": 7200,
        "quotes": [{
            "symbol": "EURUSD", "time": 1_700_000_100, "bid": 1.1, "ask": 1.1002,
            "point": 0.00001, "digits": 5,
        }],
    }
    first = client.post("/api/ingest/quotes", json=payload, headers=KEY)
    assert first.status_code == 200 and first.json() == {"stored": 1}

    older = {**payload, "quotes": [{**payload["quotes"][0], "time": 1_700_000_000, "bid": 1.0, "ask": 1.1}]}
    assert client.post("/api/ingest/quotes", json=older, headers=KEY).status_code == 200
    invalid = {**payload, "quotes": [{**payload["quotes"][0], "ask": 1.09}]}
    assert client.post("/api/ingest/quotes", json=invalid, headers=KEY).status_code == 422

    with SessionLocal() as session:
        quote = session.get(QuoteRow, "EURUSD")
        assert (quote.observed_t, quote.bid, quote.ask) == (1_700_000_100, 1.1, 1.1002)


def test_failed_alert_delivery_retries_and_records_final_status(client, monkeypatch):
    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        alert = AlertRow(key="retry-me", kind="setup", symbol="EURUSD", title="Setup", body="Body")
        session.add(alert)
        session.flush()
        delivery = AlertDeliveryRow(
            alert_id=alert.id, channel="email", payload="", status="pending",
            attempts=0, next_attempt_at=now - timedelta(seconds=1), updated_at=now,
        )
        session.add(delivery)
        session.commit()
        delivery_id = delivery.id

    outcomes = iter([False, True])
    monkeypatch.setattr(notify, "configured", lambda cfg, channel: True)
    monkeypatch.setattr(notify, "send_channel", lambda *args: next(outcomes))
    cfg = Settings(_env_file=None)
    assert deliver_due(cfg) == {"delivered": 0, "failed": 0}
    with SessionLocal() as session:
        delivery = session.get(AlertDeliveryRow, delivery_id)
        assert delivery.status == "pending" and delivery.attempts == 1
        delivery.next_attempt_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        session.commit()

    assert deliver_due(cfg) == {"delivered": 1, "failed": 0}
    with SessionLocal() as session:
        delivery = session.get(AlertDeliveryRow, delivery_id)
        assert delivery.status == "delivered" and delivery.attempts == 2


def test_alert_rules_apply_grade_threshold_quiet_hours_and_cooldown(client):
    now = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
    with SessionLocal() as session:
        owner = WebUser(email="rules@example.com", password_hash="unused", role="trader")
        session.add(owner)
        session.flush()
        rule = AlertRuleRow(
            owner_id=owner.id, symbol="EURUSD", kind="setup_grade", enabled=True,
            channels='["email"]', minimum_grade="B", timezone="UTC", cooldown_minutes=60,
        )
        session.add(rule)
        session.commit()
        rule_id = rule.id

    cfg = Settings(_env_file=None)
    with SessionLocal() as session:
        assert trigger_rules(
            session, symbol="EURUSD", kind="setup_grade", event_key="low",
            title="Low grade", body="not enough", grade="C", cfg=cfg, now=now,
        ) == []
        keys = trigger_rules(
            session, symbol="EURUSD", kind="setup_grade", event_key="first",
            title="Qualifying setup", body="system result", grade="A", cfg=cfg, now=now,
        )
        assert len(keys) == 1
        session.commit()

    with SessionLocal() as session:
        assert trigger_rules(
            session, symbol="EURUSD", kind="setup_grade", event_key="second",
            title="Another setup", body="cooldown", grade="A+", cfg=cfg, now=now,
        ) == []
        rule = session.get(AlertRuleRow, rule_id)
        rule.cooldown_until = now - timedelta(seconds=1)
        session.commit()
        assert len(trigger_rules(
            session, symbol="EURUSD", kind="setup_grade", event_key="second",
            title="Another setup", body="after cooldown", grade="A+", cfg=cfg, now=now,
        )) == 1


def test_test_notify(client):
    r = client.post("/api/test-notify", headers=KEY)
    assert r.status_code == 200 and ("sms", "SNR system test: SMS delivery works.") in client.sent


def test_storyline_level_replaces_tp_only_when_profitable():
    setup = {"side": "buy", "entry": 1.2, "sl": 1.1, "tp": 1.3, "tp_pips": 100,
             "tp_note": "calculated", "rr": 1.0, "daily_dir": "bullish"}
    _apply_storyline_target(setup, [SimpleNamespace(direction="bullish", level_price=1.23456)], 0.0001)
    assert setup["tp"] == 1.23456 and setup["tp_pips"] == 345.6
    assert setup["tp_note"] == "TP at aligned daily storyline level"

    setup["tp"] = 1.3
    _apply_storyline_target(setup, [SimpleNamespace(direction="bullish", level_price=1.1)], 0.0001)
    assert setup["tp"] == 1.3


def test_storyline_alert_shares_exact_five_decimal_level():
    event = SimpleNamespace(tf="D1", direction="bullish", level_price=1.23456, level_kind="support",
                            trigger_t=1_000, strength="same", effective_t=2_000, candle_t=500)
    message = storyline_msg("EURUSD", event, "aligned")
    assert "1.23456" in message.body
    assert "storyline TP" in message.body


def test_entry_touch_and_no_fill_expiry_are_both_reported(client):
    with SessionLocal() as session:
        session.add_all([
            SetupRow(symbol="XAUUSD", side="buy", h4_t=0, entry=100, sl=90, tp=120, rr=2,
                     expiry_t=25000, status="armed", detail="{}"),
            SetupRow(symbol="XAUUSD", side="sell", h4_t=0, entry=110, sl=120, tp=90, rr=2,
                     expiry_t=14400, status="armed", detail="{}"),
        ])
        session.flush()
        messages = _update_setups(session, "XAUUSD", [Bar(14400, 101, 102, 99, 100)],
                                  Settings(_env_file=None))
        session.commit()
        assert {message.kind for message in messages} == {"touched", "expired"}
        assert any("entry level touched" in message.body for message in messages)
        assert any("expired without a fill" in message.body for message in messages)


def test_stop_management_alerts_and_persists_both_levels(client):
    with SessionLocal() as session:
        row = SetupRow(symbol="XAUUSD", side="buy", h4_t=0, entry=100, sl=90, tp=120, rr=2,
                       expiry_t=20000, status="touched", touched_t=1000, detail="{}")
        session.add(row)
        session.flush()
        messages = _update_setups(
            session, "XAUUSD",
            [Bar(4600, 102, 110, 101, 109), Bar(8200, 109, 116, 106, 115)],
            Settings(_env_file=None),
        )
        session.commit()
        assert [message.kind for message in messages] == ["sl_update", "sl_update"]
        assert "50%" in messages[0].title and "100.00000" in messages[0].body
        assert "75%" in messages[1].title and "105.00000" in messages[1].body
        assert row.sl == 105 and row.sl_stage == 2
        assert _update_setups(session, "XAUUSD", [Bar(8200, 109, 116, 106, 115)],
                              Settings(_env_file=None)) == []


def test_setup_outcome_r_uses_initial_risk_and_advisory_stop_stage(client):
    with SessionLocal() as session:
        trailed = SetupRow(
            symbol="XAUUSD", side="buy", h4_t=0, entry=100, sl=105, initial_sl=90, tp=120,
            rr=2, expiry_t=20000, status="touched", touched_t=1000, sl_stage=2, detail="{}",
        )
        target = SetupRow(
            symbol="EURUSD", side="sell", h4_t=0, entry=1.2, sl=1.3, initial_sl=1.3, tp=1.0,
            rr=2, expiry_t=20000, status="touched", touched_t=1000, detail="{}",
        )
        session.add_all([trailed, target])
        _update_setups(session, "XAUUSD", [Bar(4600, 110, 121, 104, 115)], Settings(_env_file=None))
        _update_setups(session, "EURUSD", [Bar(4600, 1.2, 1.31, 0.99, 1.05)], Settings(_env_file=None))
        session.flush()

        assert (trailed.status, trailed.result_price, trailed.result_r) == ("sl", 105, 0.5)
        assert (target.status, target.result_price, target.result_r) == ("sl", 1.3, -1.0)


def test_closed_trade_email_waits_for_full_position_close(client):
    open_deal = {"ticket": 3001, "time": 1_000_000, "symbol": "XAUUSD", "type": "buy",
                 "entry": "in", "volume": 1, "position_id": 9901}
    partial_close = {"ticket": 3002, "time": 1_000_060, "symbol": "XAUUSD", "type": "sell",
                     "entry": "out", "volume": 0.4, "profit": 2, "position_id": 9901}
    final_close = {"ticket": 3003, "time": 1_000_120, "symbol": "XAUUSD", "type": "sell",
                   "entry": "out", "volume": 0.6, "profit": -2, "position_id": 9901}
    for deal in (open_deal, partial_close):
        response = client.post("/api/ingest/deals", headers=KEY,
                               json={"server_time": 1_000_200, "deals": [deal]})
        assert response.status_code == 200
        assert not any("Trade closed" in subject for kind, subject in client.sent if kind == "email")

    response = client.post("/api/ingest/deals", headers=KEY,
                           json={"server_time": 1_000_200, "deals": [final_close]})
    assert response.status_code == 200
    assert any("Trade closed: BREAK-EVEN" in subject for kind, subject in client.sent if kind == "email")


def test_email_template_escapes_dynamic_content():
    html = notify._email_html("<script>bad</script>", "price < 2\nsecond line")
    assert "&lt;script&gt;bad&lt;/script&gt;" in html
    assert "price &lt; 2<br />second line" in html
    assert "SNR STORYLINE ALERTS" in html
    assert 'src="cid:snr-logo"' in html
    assert 'width="170"' in html


def test_send_email_embeds_the_logo(monkeypatch):
    sent = []

    class SMTP:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def ehlo(self):
            pass

        def starttls(self):
            pass

        def send_message(self, message):
            sent.append(message)

    monkeypatch.setattr(notify.smtplib, "SMTP", SMTP)
    cfg = SimpleNamespace(smtp_host="smtp.example.com", smtp_port=587, smtp_ssl=False,
                          smtp_user="", smtp_password="", email_from="sender@example.com",
                          email_to="recipient@example.com")

    assert notify.send_email(cfg, "Alert", "Body")
    logo_parts = [part for part in sent[0].walk() if part.get("Content-ID") == "<snr-logo>"]
    assert len(logo_parts) == 1
    assert logo_parts[0].get_content_type() == "image/jpeg"
    assert logo_parts[0].get_content_disposition() == "inline"
