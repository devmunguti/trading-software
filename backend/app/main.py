from __future__ import annotations

import asyncio
import hmac
import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response as StarletteResponse
from starlette.types import Scope

from . import service
from .config import Settings, get_settings, resolve_pip
from .deliveries import deliver_alert_keys, deliver_due
from .db import AlertRow, QuoteRow, SessionLocal, SetupRow, SymbolMeta, init_db, load_bars
from .engine.setup import detect_confirmation
from .notify import Message, dispatch
from .schemas import BarsPayload, DealsPayload, QuotesPayload
from .web import bootstrap_admin, bootstrap_single_user, router as web_router

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("snr")


def session_dep():
    with SessionLocal() as s:
        yield s


def auth(x_api_key: str = Header(default=""), cfg: Settings = Depends(get_settings)):
    if not cfg.ingest_api_key:
        raise HTTPException(503, "INGEST_API_KEY is not configured on the server")
    if not hmac.compare_digest(x_api_key, cfg.ingest_api_key):
        raise HTTPException(401, "bad api key")


async def _kz_loop():
    cfg = get_settings()
    while True:
        try:
            def work():
                with SessionLocal() as s:
                    return service.killzone_tick(s, cfg)
            await asyncio.to_thread(work)
        except Exception:  # noqa: BLE001
            log.exception("kill-zone loop")
        await asyncio.sleep(30)


async def _delivery_loop():
    cfg = get_settings()
    while True:
        try:
            await asyncio.to_thread(deliver_due, cfg)
        except Exception:  # noqa: BLE001
            log.exception("alert delivery worker")
        await asyncio.sleep(5)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    cfg = get_settings()
    if cfg.web_auth_mode == "single_user":
        bootstrap_single_user(cfg)
    else:
        bootstrap_admin(cfg)
    tasks = [asyncio.create_task(_delivery_loop())]
    if cfg.killzone_reminders:
        tasks.append(asyncio.create_task(_kz_loop()))
    yield
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


app = FastAPI(title="SNR Storylines Backend", lifespan=lifespan)


@app.get("/health")
def health():
    return {"ok": True, "time": datetime.now(timezone.utc).isoformat()}


@app.post("/api/ingest/bars", dependencies=[Depends(auth)])
def ingest_bars(p: BarsPayload, bg: BackgroundTasks, s=Depends(session_dep), cfg: Settings = Depends(get_settings)):
    info, msgs = service.ingest_bars(s, p, cfg)
    if msgs:
        bg.add_task(deliver_alert_keys, cfg, [message.key for message in msgs])
    return info


@app.post("/api/ingest/deals", dependencies=[Depends(auth)])
def ingest_deals(p: DealsPayload, bg: BackgroundTasks, s=Depends(session_dep), cfg: Settings = Depends(get_settings)):
    info, msgs = service.ingest_deals(s, p, cfg)
    if msgs:
        bg.add_task(deliver_alert_keys, cfg, [message.key for message in msgs])
    return info


@app.post("/api/ingest/quotes", dependencies=[Depends(auth)])
def ingest_quotes(p: QuotesPayload, s=Depends(session_dep), cfg: Settings = Depends(get_settings)):
    received_at = datetime.now(timezone.utc)
    stored = 0
    for item in p.quotes:
        meta = s.get(SymbolMeta, item.symbol)
        pip = resolve_pip(item.symbol, item.point, item.digits, cfg.pips())
        if meta is None:
            meta = SymbolMeta(
                symbol=item.symbol, point=item.point, digits=item.digits, pip=pip,
                utc_offset=p.server_utc_offset, updated_at=received_at,
            )
            s.add(meta)
        else:
            meta.point, meta.digits, meta.pip, meta.utc_offset, meta.updated_at = (
                item.point, item.digits, pip, p.server_utc_offset, received_at,
            )
        meta.last_quote_received_at = received_at
        quote = s.get(QuoteRow, item.symbol)
        is_current = True
        if quote is None:
            quote = QuoteRow(symbol=item.symbol, observed_t=item.time, bid=item.bid, ask=item.ask,
                             utc_offset=p.server_utc_offset, received_at=received_at)
            s.add(quote)
        elif item.time >= quote.observed_t:
            quote.observed_t, quote.bid, quote.ask = item.time, item.bid, item.ask
            quote.utc_offset, quote.received_at = p.server_utc_offset, received_at
        else:
            is_current = False
        stored += 1
        if is_current:
            service.on_quote(s, item.symbol, item.bid, item.ask, item.time, cfg)
    s.commit()
    return {"stored": stored}


@app.get("/api/symbols", dependencies=[Depends(auth)])
def symbols(s=Depends(session_dep)):
    return [{"symbol": r.symbol, "pip": r.pip, "digits": r.digits, "utc_offset": r.utc_offset,
             "last_quote_received_at": r.last_quote_received_at}
            for r in s.execute(select(SymbolMeta)).scalars()]


@app.get("/api/state/{symbol}", dependencies=[Depends(auth)])
def state(symbol: str, s=Depends(session_dep), cfg: Settings = Depends(get_settings)):
    return service.snapshot(s, symbol, cfg)


@app.get("/api/setups", dependencies=[Depends(auth)])
def setups(symbol: str | None = None, limit: int = 50, s=Depends(session_dep)):
    q = select(SetupRow).order_by(SetupRow.id.desc()).limit(min(limit, 500))
    if symbol:
        q = q.where(SetupRow.symbol == symbol)
    return [{"id": r.id, "symbol": r.symbol, "side": r.side, "entry": r.entry, "sl": r.sl,
             "initial_sl": r.initial_sl, "tp": r.tp, "rr": r.rr, "status": r.status, "sl_stage": r.sl_stage,
             "result_price": r.result_price, "result_r": r.result_r, "grade": r.grade,
             "h4_t": r.h4_t, "expiry_t": r.expiry_t,
             "detail": json.loads(r.detail)}
            for r in s.execute(q).scalars()]


@app.get("/api/alerts", dependencies=[Depends(auth)])
def alerts(limit: int = 50, s=Depends(session_dep)):
    rows = s.execute(select(AlertRow).order_by(AlertRow.id.desc()).limit(min(limit, 500))).scalars()
    return [{"id": r.id, "kind": r.kind, "symbol": r.symbol, "title": r.title, "created_at": r.created_at} for r in rows]


@app.get("/api/debug/setup/{symbol}", dependencies=[Depends(auth)])
def debug_setup(symbol: str, s=Depends(session_dep), cfg: Settings = Depends(get_settings)):
    """Dry-run the confirmation detector on the latest closed H4 candle (nothing is saved or sent)."""
    meta = s.get(SymbolMeta, symbol)
    if not meta:
        raise HTTPException(404, "unknown symbol")
    bars = service._bars(s, symbol)
    ev = service.compute_storylines(bars, cfg)
    setup, checks = detect_confirmation(h4=bars["H4"], h1=bars["H1"], d1=bars["D1"], daily_dir=service._dir(ev, "D1"),
                                        weekly_dir=service._dir(ev, "W1"), pip=meta.pip, utc_offset=meta.utc_offset,
                                        cfg=cfg)
    return {"setup": setup, "checks": checks}


@app.post("/api/test-notify", dependencies=[Depends(auth)])
def test_notify(cfg: Settings = Depends(get_settings)):
    m = Message("test", "test", "", "SNR system test", "If you can read this, email delivery works.",
                "SNR system test: SMS delivery works.")
    cfg2 = cfg.model_copy(update={"email_kinds": "all", "sms_kinds": "all"})
    return dispatch(cfg2, [m])


app.include_router(web_router)

frontend_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if frontend_dist.is_dir():
    class SPAStaticFiles(StaticFiles):
        async def get_response(self, path: str, scope: Scope) -> StarletteResponse:
            try:
                return await super().get_response(path, scope)
            except StarletteHTTPException as error:
                if error.status_code != 404 or path == "api" or path.startswith(("api/", "assets/")):
                    raise
                return await super().get_response("index.html", scope)

    app.mount("/", SPAStaticFiles(directory=frontend_dist, html=True), name="web-ui")
