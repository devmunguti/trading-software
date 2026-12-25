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
from .config import Settings, get_settings
from .db import AlertRow, SessionLocal, SetupRow, SymbolMeta, init_db, load_bars
from .engine.setup import detect_confirmation
from .notify import Message, dispatch
from .schemas import BarsPayload, DealsPayload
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
            msgs = await asyncio.to_thread(work)
            if msgs:
                await asyncio.to_thread(dispatch, cfg, msgs)
        except Exception:  # noqa: BLE001
            log.exception("kill-zone loop")
        await asyncio.sleep(30)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    cfg = get_settings()
    if cfg.web_auth_mode == "single_user":
        bootstrap_single_user(cfg)
    else:
        bootstrap_admin(cfg)
    task = asyncio.create_task(_kz_loop()) if get_settings().killzone_reminders else None
    yield
    if task:
        task.cancel()


app = FastAPI(title="SNR Storylines Backend", lifespan=lifespan)


@app.get("/health")
def health():
    return {"ok": True, "time": datetime.now(timezone.utc).isoformat()}


@app.post("/api/ingest/bars", dependencies=[Depends(auth)])
def ingest_bars(p: BarsPayload, bg: BackgroundTasks, s=Depends(session_dep), cfg: Settings = Depends(get_settings)):
    info, msgs = service.ingest_bars(s, p, cfg)
    if msgs:
        bg.add_task(dispatch, cfg, msgs)
    return info


@app.post("/api/ingest/deals", dependencies=[Depends(auth)])
def ingest_deals(p: DealsPayload, bg: BackgroundTasks, s=Depends(session_dep), cfg: Settings = Depends(get_settings)):
    info, msgs = service.ingest_deals(s, p, cfg)
    if msgs:
        bg.add_task(dispatch, cfg, msgs)
    return info


@app.get("/api/symbols", dependencies=[Depends(auth)])
def symbols(s=Depends(session_dep)):
    return [{"symbol": r.symbol, "pip": r.pip, "digits": r.digits, "utc_offset": r.utc_offset}
            for r in s.execute(select(SymbolMeta)).scalars()]


@app.get("/api/state/{symbol}", dependencies=[Depends(auth)])
def state(symbol: str, s=Depends(session_dep), cfg: Settings = Depends(get_settings)):
    return service.snapshot(s, symbol, cfg)


@app.get("/api/setups", dependencies=[Depends(auth)])
def setups(symbol: str | None = None, limit: int = 50, s=Depends(session_dep)):
    q = select(SetupRow).order_by(SetupRow.id.desc()).limit(min(limit, 500))
    if symbol:
        q = q.where(SetupRow.symbol == symbol)
    return [{"id": r.id, "symbol": r.symbol, "side": r.side, "entry": r.entry, "sl": r.sl, "tp": r.tp, "rr": r.rr,
             "status": r.status, "sl_stage": r.sl_stage, "grade": r.grade, "detail": json.loads(r.detail)}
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
