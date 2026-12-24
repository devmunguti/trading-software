<<<<<<< HEAD
# SNR Storylines Trading Alert System

## 1. Overview

This system turns MetaTrader 5 (MT5) market data into non-trading alerts based on SNR
support/resistance storylines, structure breaks, confirmation setups, and trade-limit rules.
MT5 is used as the data source, while the FastAPI backend performs the analysis and sends
notifications.

The intended users are discretionary traders who want to:

- follow monthly, weekly, and daily storyline direction;
- find higher-timeframe levels and H4/H1 confirmations;
- receive suggested limit-entry, stop-loss, take-profit, and expiry values;
- receive reminders about kill zones and manual stop-loss updates;
- monitor entry touches, setup expiries, and closed-trade outcomes;
- receive warnings when configured daily-trade or consecutive-loss limits are reached.

The system **does not place, modify, or cancel orders**. It only analyzes data and sends
advice and reminders. All trade management remains manual. This README describes the
implemented behavior, not a guarantee of trading profitability.

## 2. Tech stack

| Area | Technology |
|---|---|
| Market-data source | MetaTrader 5 Expert Advisor in MQL5 |
| API | Python 3, FastAPI |
| ASGI server | Uvicorn |
| Data validation | Pydantic and Pydantic Settings |
| Database ORM | SQLAlchemy 2 |
| Databases | SQLite for local/test use; PostgreSQL for Render deployment |
| PostgreSQL driver | psycopg |
| Email | SMTP, including optional STARTTLS or implicit TLS |
| SMS | httpSMS API at `https://api.httpsms.com` |
| Scheduling loops | Python `asyncio` background task |
| Windows launcher | PowerShell and Batch |
| Tests | pytest and FastAPI TestClient |
| Deployment | Render Blueprint |

Dependency details are in [backend/requirements.txt](backend/requirements.txt).

## 3. Architecture

```mermaid
flowchart LR
    MT5[MT5 terminal] --> EA[MQL5 SNR feeder]
    EA -->|closed H1/H4/D1/W1/MN1 candles and closed deals| API[FastAPI backend]
    API --> Engine[Analysis engine]
    Engine --> Levels[Support and resistance levels]
    Engine --> Structure[Structure-break detector]
    Engine --> Story[Monthly / weekly / daily storylines]
    Engine --> Setup[H4 / H1 confirmation setup]
    API --> DB[(SQLite or PostgreSQL)]
    API --> Notify[Notification dispatcher]
    Notify --> Email[SMTP email]
    Notify --> SMS[httpSMS Android gateway]
```

The entry point is [backend/app/main.py](backend/app/main.py). It creates the FastAPI app,
initializes the database, starts the optional kill-zone loop, registers API routes, and
authenticates mutation and read routes.

The main flow is:

1. The MQL5 EA reads closed candles and deal history from MT5.
2. The EA sends JSON to `/api/ingest/bars` or `/api/ingest/deals`.
3. The service layer stores the input and runs the relevant analysis.
4. The engine calculates levels, structure breaks, storylines, and confirmation setups.
5. The service deduplicates alert keys and stores them.
6. FastAPI dispatches each new alert by email and/or SMS according to configuration.

## 4. Project structure

| Path | Purpose |
|---|---|
| [README.md](README.md) | Project documentation |
| [mql5/SNR_Feeder.mq5](mql5/SNR_Feeder.mq5) | MT5 data feeder; sends closed candles and deal history only |
| [Run SNR.bat](Run%20SNR.bat) | Windows double-click launcher |
| [Run SNR.ps1](Run%20SNR.ps1) | Starts or stops the local server and opens `/docs` |
| [trading signal terminal codes.txt](trading%20signal%20terminal%20codes.txt) | Short local Uvicorn command used by the project |
| [my logo.jpeg](my%20logo.jpeg) | Image embedded in HTML emails |
| [backend/app/main.py](backend/app/main.py) | FastAPI app, routes, authentication, lifespan loop |
| [backend/app/config.py](backend/app/config.py) | Environment settings and kill-zone configuration |
| [backend/app/db.py](backend/app/db.py) | SQLAlchemy models, database initialization, upserts |
| [backend/app/schemas.py](backend/app/schemas.py) | Pydantic request models and bar/deal validation |
| [backend/app/service.py](backend/app/service.py) | Bar/deal ingestion, orchestration, setup updates, snapshots |
| [backend/app/messages.py](backend/app/messages.py) | Email/SMS alert text generation |
| [backend/app/notify.py](backend/app/notify.py) | SMTP and httpSMS delivery and routing |
| [backend/app/engine/levels.py](backend/app/engine/levels.py) | Support/resistance, flips, and rejections |
| [backend/app/engine/structure.py](backend/app/engine/structure.py) | Swing and structure-break detection |
| [backend/app/engine/storyline.py](backend/app/engine/storyline.py) | Monthly/weekly/daily storyline detection |
| [backend/app/engine/setup.py](backend/app/engine/setup.py) | H4/H1 confirmation setup detector |
| [backend/app/engine/types.py](backend/app/engine/types.py) | Bar dataclass and timeframe constants |
| [backend/tests/conftest.py](backend/tests/conftest.py) | Test database and API-key environment |
| [backend/tests/test_engine.py](backend/tests/test_engine.py) | Level, structure, storyline, and setup tests |
| [backend/tests/test_api.py](backend/tests/test_api.py) | API, notification, deduplication, and lifecycle tests |
| [backend/render.yaml](backend/render.yaml) | Render web-service and database Blueprint |
| [backend/.env.example](backend/.env.example) | Environment-variable template |

## 5. Setup

### Local backend on Windows

```powershell
cd "C:\trading software\backend"
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open:

- API documentation: `http://127.0.0.1:8000/docs`
- Health check: `http://127.0.0.1:8000/health`

The included launcher can start and stop the server by double-clicking
[Run SNR.bat](Run%20SNR.bat). It uses `backend/.venv` when present, writes logs in
`backend/snr-server.*.log`, and opens `/docs`.

### Environment variables

Settings are declared in [backend/app/config.py](backend/app/config.py). Pydantic loads
values from `backend/.env`, with environment variables taking precedence.

| Variable | Purpose | Default |
|---|---|---|
| `INGEST_API_KEY` | Required shared key in the `X-API-Key` header | empty |
| `DATABASE_URL` | SQLAlchemy URL | `sqlite:///./snr.db` |
| `SMTP_HOST` | SMTP server | empty |
| `SMTP_PORT` | SMTP port | `587` |
| `SMTP_SSL` | Use SMTP SSL/TLS directly | `false` |
| `SMTP_USER` | SMTP login user | empty |
| `SMTP_PASSWORD` | SMTP login password | empty |
| `EMAIL_FROM` | Sender address | empty |
| `EMAIL_TO` | Comma-separated recipient addresses | empty |
| `HTTPSMS_API_KEY` | httpSMS API key | empty |
| `HTTPSMS_FROM` | Registered Android phone number, E.164 | empty |
| `HTTPSMS_TO` | Comma-separated SMS recipients, E.164 | empty |
| `HTTPSMS_BASE_URL` | httpSMS base URL | `https://api.httpsms.com` |
| `EMAIL_KINDS` | `all` or comma-separated alert kinds | `all` |
| `SMS_KINDS` | `all` or comma-separated alert kinds | setup,storyline,warning,touched,expired,sl_update,closed |
| `PIP_OVERRIDES` | JSON symbol-to-pip-size overrides | `{"XAUUSD":0.1,"GOLD":0.1}` |
| `SL_PIPS` | Default stop size | `20` |
| `SL_PIPS_VOLATILE` | Wider stop size when volatility threshold applies | `25` |
| `VOLATILE_ATR_PIPS` | H1 ATR threshold that selects the wider stop; `0` disables | `0` |
| `TP_PIPS` | Default take-profit distance | `100` |
| `MIN_RR_CLOSER_TARGET` | Minimum R required before a nearer obstacle replaces TP | `3` |
| `REFINE_MAX_PIPS` | Maximum H1 refinement distance from the H4 level | `30` |
| `D1_OVERLAP_PIPS` | D1-level overlap tag distance | `15` |
| `LIQUIDITY_PIPS` | Liquidity-near-level tag distance | `60` |
| `ASIA_HOURS` | Hours at the start of the broker day considered Asia | `8` |
| `SWING_N` | Swing size used for W1/D1/MN1 structure breaks | `2` |
| `H1_SWING_N` | Swing size used for H1 structure breaks | `1` |
| `STORYLINE_SIG_WINDOW` | Candle window used to establish A/V significance | `2` |
| `STORYLINE_INCLUDE_OC` | Include open-close levels in storylines | `false` |
| `BREAK_WINDOW_NEXT` | Allow a lower-TF break in the next higher-TF candle | `true` |
| `H4_LOOKBACK` | H4-level lookback size | `150` |
| `H1_LOOKBACK` | H1-level/structure lookback size | `400` |
| `WEEKLY_ALIGNMENT` | `off`, `tag`, or `strict` | `tag` |
| `BLOCK_ASIA_SIGNALS` | Skip confirmation setups in the Asia window | `true` |
| `DAILY_BRIEF` | Send one briefing on a new D1 close | `true` |
| `KILLZONE_REMINDERS` | Enable 30-second kill-zone reminder loop | `false` |
| `NOTIFY_EXPIRED` | Send alerts for setups that expire unfilled | `true` |
| `MAX_TRADES_PER_DAY` | Trade-count warning threshold | `3` |
| `MAX_CONSECUTIVE_LOSSES` | Consecutive-loss warning threshold | `3` |

Do not commit real credentials. The test suite loads `test_snr.db` and a test key through
[backend/tests/conftest.py](backend/tests/conftest.py).

### MT5 setup

1. Copy [mql5/SNR_Feeder.mq5](mql5/SNR_Feeder.mq5) into `MQL5/Experts/`.
2. Compile it in MetaEditor.
3. In MT5, enable **Allow WebRequest for listed URL** and add the backend origin.
4. Attach the EA to a chart. The EA does not depend on the chart symbol; it monitors all
   symbols currently in Market Watch.
5. Set `InpBackendUrl` to the FastAPI origin and `InpApiKey` to `INGEST_API_KEY`.
6. Keep MT5 running. WebRequest is not supported in the Strategy Tester.

The EA uploads historical candles on its first symbol/timeframe connection. `InpResendAll=true`
deletes its local upload checkpoints on the next initialization and forces a new backfill.

### Render

[backend/render.yaml](backend/render.yaml) defines a Python web service and PostgreSQL database.
The Blueprint uses `uvicorn app.main:app --host 0.0.0.0 --port $PORT`. Configure the `sync:false`
SMTP, httpSMS, and sender values in Render. The `DATABASE_URL` and `INGEST_API_KEY` are wired
for you.

## 6. Data model

SQLAlchemy models are defined in [backend/app/db.py](backend/app/db.py). Candle, setup, event,
and alert identifiers are logical rather than foreign-key relationships.

```mermaid
erDiagram
    CANDLES {
        string symbol PK
        string tf PK
        bigint t PK
        float o
        float h
        float l
        float c
        bigint v
    }
    SYMBOL_META {
        string symbol PK
        float point
        int digits
        float pip
        int utc_offset
        datetime updated_at
    }
    STORYLINE_EVENTS {
        int id PK
        string symbol
        string tf
        string direction
        bigint trigger_t
        bigint effective_t
        bigint candle_t
        float level_price
        string strength
        datetime created_at
    }
    SETUPS {
        int id PK
        string symbol
        string side
        bigint h4_t
        float entry
        float sl
        float tp
        float rr
        bigint expiry_t
        string status
        bigint touched_t
        bigint closed_t
        int sl_stage
        string grade
        text detail
        datetime created_at
    }
    ALERTS {
        int id PK
        string key UK
        string kind
        string symbol
        string title
        text body
        datetime created_at
    }
    DEALS {
        bigint ticket PK
        bigint t
        string symbol
        string type
        string entry
        float volume
        float price
        float profit
        bigint magic
        bigint position_id
    }
```

Important relationships:

- `candles`, keyed by `(symbol, tf, bar-open-time)`, hold ingested closed and backfilled bars.
- `symbol_meta` stores the latest point size, digits, derived pip size, and server/UTC offset.
- `storyline_events` is unique by `(symbol, tf, direction, trigger_t)`.
- `setups` is unique by `(symbol, h4_t, side)`.
- `alerts.key` is unique, which deduplicates repeated analysis and message delivery.
- `deals.ticket` is unique. MT5 `position_id` groups partial closes for a single outcome.

## 7. Core logic

### 7.1 Level detection

Implemented in [backend/app/engine/levels.py](backend/app/engine/levels.py):

1. Walk bars from oldest to newest.
2. A bullish candle followed by a bearish candle creates an **A/resistance** level at
   the bullish candle's close.
3. A bearish candle followed by a bullish candle creates a **V/support** level at the
   bearish candle's close.
4. If open-close mode is enabled, two bullish candles create support and two bearish candles
   create resistance.
5. A resistance level becomes support after a close above it: this is an RBS/SBR style flip.
6. A mirror close below a support level makes it resistance.
7. A wick touches the level but a close remains on the original side; it counts as a
   rejection. Open-close levels are controlled separately.

An A/V level is significant only when its close is the extreme in the configured close
window. Otherwise it remains inactive for rejection/storyline purposes.

### 7.2 Structure breaks

Implemented in [backend/app/engine/structure.py](backend/app/engine/structure.py):

1. Find unique swing highs and swing lows across closing prices.
2. For a bearish state, require lower swing highs and lower swing lows.
3. A later close below the latest relevant swing low confirms bearish structure.
4. For a bullish state, require higher swing highs and higher swing lows.
5. A later close above the latest relevant swing high confirms bullish structure.

The monthly, weekly, and daily storylines use the next lower timeframe for this check:
monthly→weekly, weekly→daily, and daily→H4.

### 7.3 Storyline detection

Implemented in [backend/app/engine/storyline.py](backend/app/engine/storyline.py):

1. Detect a same-direction level rejection on the storyline timeframe.
2. Find a structure break on the lower timeframe.
3. The break must occur inside the rejecting candle or, optionally, the following candle.
4. Both conditions must match for that direction and timeframe.
5. A storyline event remains current until the opposite direction starts.
6. The system stores only one event for a `(symbol, tf, direction, trigger_t)` combination.

Alignment text is:

- monthly, weekly, and daily all agree: aligned;
- at least two known levels agree: available storylines agree;
- conflicting known directions: mixed/consolidation;
- no storyline: no identified bias.

### 7.4 H4/H1 confirmation setup

Implemented in [backend/app/engine/setup.py](backend/app/engine/setup.py). It runs after
every non-backfill H4 close:

1. Skip Asian-session H4 candles when `BLOCK_ASIA_SIGNALS=true`.
2. Require a daily storyline. In strict weekly mode, the weekly direction must match it.
3. Require the latest H4 candle to reject an H4 level in that direction.
4. Require an H1 structure break, or an H1 open-close break, inside that H4 candle.
5. Choose the newest relevant H4 level or fall back to the rejected level.
6. Refine the entry to an H1 level within `REFINE_MAX_PIPS`, if a suitable level exists.
7. Set the stop to the configured 20-pip default or 25-pip volatile default.
8. Set the default TP to 100 pips away.
9. Replace TP with the nearest valid H4 obstacle or daily liquidity target only when it is
   at least `MIN_RR_CLOSER_TARGET` times the risk and is nearer than the default TP.
10. For a profitable aligned daily storyline level, the service may replace TP with that
    level.
11. Assign heuristic A/B/C quality tags and a grade (A: 5+, B: 3+, C: otherwise).
12. Set expiry to the close of the next H4 candle.

The A/B/C score is explicitly an implementation heuristic, not an encoded course rule.

### 7.5 Setup lifecycle

1. **Armed:** the setup is stored and an alert is sent.
2. **Touched:** an H1 wick crosses the limit entry in the buy/sell direction.
3. **Expired:** an armed setup has not filled before its expiry.
4. **Touched and monitored:** after fill, H1 bars are checked for SL and TP hits.
5. SL is conservative: if one bar hits both stop and target, stop-loss handling wins.
6. At 50% of entry-to-TP progress, the advisory stop moves to break-even.
7. At 75%, the advisory stop moves to 25% of the original entry-to-TP move.

The system does not modify the actual stop. It only sends an alert and stores the calculated
new stop stage.

### 7.6 Deal limits and outcomes

The deal ingestion path in [backend/app/service.py](backend/app/service.py):

- stores each MT5 ticket once;
- ignores deal payload entries older or newer than the 12-hour `recent` window for alerts;
- sends a trade-limit warning when entry deals that day reach or exceed the configured maximum;
- sends a loss-streak warning after the configured consecutive losing exits;
- waits until partial exits add up to the opening volume before reporting a position close;
- sums profit, swap, and commission that arrived in the MQL5 deal payload.

MT5 sends deal profit as `DEAL_PROFIT + DEAL_SWAP + DEAL_COMMISSION`.

## 8. Main workflows

### Candle ingestion

1. MT5's timer runs every configured interval.
2. The EA reads the latest fully closed bar (`iTime(..., 1)`).
3. On first connection, it backfills a timeframe's configured history.
4. On later runs, it uploads bars after the local MT5 checkpoint.
5. It chunks requests to `InpChunkBars`.
6. The backend upserts `(symbol, tf, open-time)` rows.
7. The final chunk triggers analysis unless the upload is marked as backfill.
8. A successful upload advances the MT5 checkpoint.

### Storyline and setup alert

1. H4/H1/D1/W1/MN1 data is loaded from the database.
2. Monthly, weekly, and daily storylines are recalculated.
3. New storyline events are inserted and deduplicated.
4. Fresh storyline events are added to the alert queue.
5. On an H4 close, the setup detector is run.
6. A setup is inserted only once for `(symbol, h4_t, side)`.
7. Alert text is generated and routed by kind.

### Read snapshot

1. A caller requests `/api/state/{symbol}`.
2. The backend loads available bars and recomputes storylines.
3. It calculates alignment, guidance, nearby W1/D1/H4 levels, previous D1 high/low,
   latest bias, recent H1 direction, and the latest setup.

### Deal and trade outcome

1. MT5 scans deal history after the previous deal checkpoint.
2. It sends buy/sell entry/exit deals to `/api/ingest/deals`.
3. The backend stores unseen tickets.
4. The service updates limit/streak warnings and position outcome alerts.
5. Delivered notifications are stored in `alerts` by unique key.

## 9. Users and security

There is no human account system, role model, or login session.

| User | Access |
|---|---|
| MT5 feeder | Calls ingestion routes with `X-API-Key` |
| API/dashboard caller | Calls read routes with the same `X-API-Key` |
| Trade operator | Receives email/SMS but does not authenticate to the API |

Authentication is a single shared API key. It is checked with constant-time
`hmac.compare_digest`. A missing server key returns `503`; an incorrect header returns `401`.

Security and operational limitations:

- there is no per-user or role-based authorization;
- all protected routes share the same key;
- FastAPI interactive docs are exposed by default unless separately protected;
- credentials come from environment variables and must not be committed;
- email/SMS delivery failures are logged and returned in dispatch results;
- alert delivery is not a durable queue or retry system.

## 10. API and integrations

All routes except `/health` require `X-API-Key`. The header is required in route dependencies
through [backend/app/main.py](backend/app/main.py).

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Public health and current UTC time |
| `POST` | `/api/ingest/bars` | Ingest closed candle batches |
| `POST` | `/api/ingest/deals` | Ingest MT5 deal history |
| `GET` | `/api/symbols` | List known symbol metadata |
| `GET` | `/api/state/{symbol}` | Storylines, guidance, levels, and latest setup |
| `GET` | `/api/setups?symbol=&limit=` | Stored setup rows, newest first |
| `GET` | `/api/alerts?limit=` | Stored alert headers, newest first |
| `GET` | `/api/debug/setup/{symbol}` | Dry-run the latest H4 setup detector |
| `POST` | `/api/test-notify` | Force a test email/SMS delivery |
| `GET` | `/docs` | Interactive OpenAPI UI |

### Ingest payloads

The exact Pydantic models are in [backend/app/schemas.py](backend/app/schemas.py).

Bars:

```json
{
  "symbol": "XAUUSD",
  "tf": "H4",
  "point": 0.01,
  "digits": 2,
  "server_utc_offset": 7200,
  "backfill": false,
  "final": true,
  "bars": [[1700000000, 1, 2, 0.5, 1.5, 100]]
}
```

Deals:

```json
{
  "server_time": 1700000000,
  "server_utc_offset": 7200,
  "deals": [
    {
      "ticket": 123,
      "time": 1700000000,
      "symbol": "XAUUSD",
      "type": "buy",
      "entry": "in",
      "volume": 0.1,
      "price": 2000,
      "profit": 0,
      "magic": 0,
      "position_id": 456
    }
  ]
}
```

### Third-party integrations

- **MT5:** sends HTTP POST data through MQL5 `WebRequest`.
- **SMTP:** sends plain-text and HTML email, optionally embedding the project logo.
- **httpSMS:** sends one SMS per configured recipient using `POST /v1/messages/send`.
- **Render:** hosts the API and optionally PostgreSQL.

## 11. Testing

Run the suite from `backend`:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

The current suite has 19 tests covering level and structure logic, confirmation detection,
API authentication, backfill behavior, alert deduplication, deal limits, entry expiry,
stop updates, partial closes, HTML escaping, and notification test calls.

## 12. Known issues and risks

1. **Trading risk:** this implementation is an alert system, not an execution or risk-management
   engine. Alerts may be incorrect and must not be treated as guaranteed trade recommendations.
2. **Course interpretation:** significance windows, H1 refinement, Asia handling, A/B/C grade,
   and several target choices are implementation choices and are documented as such in code
   comments and config defaults.
3. **Broker candle boundaries:** H4 Asia and H4 setup expiry depend on broker/server H4 bar
   boundaries. A broker that uses different boundaries may produce different signals.
4. **Timezone assumptions:** kill-zone times are converted from configured IANA zones, while
   setup expiry and Asia calculations use server epoch and server/UTC offsets. Different
   broker timezone behavior should be verified.
5. **Pip calculation:** pip values default to broker-point rules, with only `XAUUSD/GOLD`
   overrides by default. Broker-specific symbols should be checked.
6. **No database migrations framework:** startup calls `create_all` and a small hard-coded
   `ALTER TABLE` compatibility check. A migration tool should be added for long-term schema changes.
7. **Database fallback risk:** database errors are not converted into user-facing API errors;
   they can surface as HTTP 500s. Operational logging and retry procedures are limited.
8. **Notification delivery:** successful analysis is committed independently of final email/SMS
   delivery, and there is no persistent retry queue. A delivered result can be lost after a
   process restart or provider outage.
9. **Kill-zone loop:** the loop runs inside the FastAPI process and checks every 30 seconds.
   Multiple web workers/processes could create duplicate checks, even though alert keys deduplicate.
10. **Monthly timeframe constant:** `TF_SECONDS["MN1"]` is an approximate 31-day period
    (`2678400`) for close-time formatting. Actual monthly candle ends are handled by
    `candle_end` using calendar dates.
11. **MT5 checkpoint limitations:** checkpoints are MT5 terminal global variables. They may
    need reset when installing, moving the terminal, or changing history settings.
12. **Deal limits:** current-day counting uses the server-time epoch day and counts entry deals
    across all symbols. Loss streaks are global across symbols rather than per-symbol.
13. **Partial close handling:** no close alert is emitted until exit volume is at least as large
    as opening volume, and missing/zero `position_id` falls back to a single-deal alert.
14. **No trend-line or decision-point detection:** [README.md](README.md) and the alert text
    mention them only as optional/manual checks; they are not implemented.
15. **No live MT5/PostgreSQL validation in this workspace:** the EA was not compiled here and
    PostgreSQL was not tested against a live server. The backend test suite uses SQLite.
16. **Free Render service/database limitations:** the Blueprint comments warn that free web
    instances may sleep and free database plans may expire. Paid plans should be used for
    persistent monitoring.
17. **API exposure:** `/docs` and read endpoints are useful but should be restricted in
    production through network controls or a reverse proxy if the API key alone is insufficient.
18. **Suggested improvements:**
    - add Alembic migrations;
    - add durable notification/outbox retries;
    - add per-worker scheduling locks;
    - add per-user roles or a broker-agnostic service account;
    - add structured logs and metrics;
    - add live EA and PostgreSQL integration tests;
    - validate broker H4 boundaries and pip calculations using fixture data;
    - add explicit timezone/broker configuration;
    - support per-symbol trade-limit state;
    - add a monitoring dashboard if the API is intended for a wider user base.
=======
# SNR + Storylines Alert System

MT5 (your PC) → **SNR_Feeder EA** → HTTPS → **FastAPI backend on Render** → **email + httpSMS** (SMS from your own Android phone).

The EA only ships *closed* candles and closed deals. All of the course logic runs in the backend
and tells you when the rules line up. **It never places trades.**

## What it does

| Course element | Implementation |
|---|---|
| Levels on closes: A / V, open-close, RBS / SBR flips, rejections | `engine/levels.py` |
| Structure break (QM) = lower highs + lower lows, then a close above the last swing high (and mirror) | `engine/structure.py` |
| Storylines M / W / D: level rejection + structure break one timeframe lower (same or next candle); ends only when the opposite starts | `engine/storyline.py` |
| Alignment, obstacles / entry timeframe (one TF lower), guidance text | `service.py` |
| Confirmation setup after every H4 close: H4 rejection → H1 break → newest H4 level refined to H1 → limit entry, SL 20, TP 100 (or nearer obstacle), expires after the next H4 candle, Asia skipped | `engine/setup.py` |
| Asian range, previous-day high/low, kill zones, weekly alignment, D1 overlap | tags on each setup |
| Max 3 trades/day, stop after 3 losses | `/api/ingest/deals` warnings |

Alerts: storyline started, daily briefing (each new D1 candle), setup armed (entry/SL/TP/expiry/why),
entry touched or expired without a fill, stop updates at 50% and 75% of the TP distance, closed-trade outcome,
and trade-limit warnings. A valid aligned daily storyline level is used as the setup TP; otherwise the calculated
setup TP remains. Stop changes are notifications only: trades and orders are never managed by the system.
Kill-zone reminders are disabled by default (`KILLZONE_REMINDERS=true` enables them).
Email gets everything; SMS gets `SMS_KINDS` (default: setup, storyline, warning, touched, expired, stop updates, trade outcomes).

## 1. Deploy the backend on Render

1. Push this folder to a GitHub repo.
2. Render → New → **Blueprint** → pick the repo (it reads `render.yaml`). Or create a Web Service manually:
   root dir `backend`, build `pip install -r requirements.txt`, start `uvicorn app.main:app --host 0.0.0.0 --port $PORT`.
3. Fill the environment variables (see `backend/.env.example`). `INGEST_API_KEY` is generated for you; copy it.
4. Use a paid web instance for real use: free instances sleep and you will miss alerts. Check Render's current
   database plan limits too (free Postgres has had an expiry).
5. Open `https://YOUR-SERVICE.onrender.com/health`, then test delivery:
   `curl -X POST https://YOUR-SERVICE.onrender.com/api/test-notify -H "X-API-Key: YOUR_KEY"`

### Email (SMTP)
Set `SMTP_HOST`, `SMTP_PORT` (587 = STARTTLS, or 465 with `SMTP_SSL=true`), `SMTP_USER`, `SMTP_PASSWORD`,
`EMAIL_FROM`, `EMAIL_TO`. For Gmail use an **App Password**.

### httpSMS
1. Install the httpSMS Android app on your phone and sign in at https://httpsms.com.
2. Copy your API key from https://httpsms.com/settings → `HTTPSMS_API_KEY`.
3. `HTTPSMS_FROM` = the phone number of that Android phone, `HTTPSMS_TO` = where to text (E.164, e.g. `+2547...`).
   The phone must be on and online, and your SIM plan pays for the SMS.

## 2. MT5 side

1. Copy `mql5/SNR_Feeder.mq5` to `MQL5/Experts/` and compile it in MetaEditor (F7).
2. MT5 → Tools → Options → Expert Advisors → tick **Allow WebRequest for listed URL** and add
   `https://YOUR-SERVICE.onrender.com`.
3. Attach the EA to one chart (any timeframe), set `InpBackendUrl` and `InpApiKey`.
   For several symbols use `InpSymbols=XAUUSD,EURUSD` (exact broker names).
4. On first start it uploads history (no alerts), then sends each newly closed bar. Check the *Experts* tab.
   Use `InpResendAll=true` for one start if you ever need to re-upload everything.
5. Keep the PC and MT5 running. WebRequest does not work in the Strategy Tester.

## 3. Read-only API (header `X-API-Key`)

`GET /api/state/{symbol}` storylines, alignment, nearest levels · `GET /api/setups` · `GET /api/alerts` ·
`GET /api/debug/setup/{symbol}` dry-run of the detector with a pass/fail line per rule (nothing is sent) ·
interactive docs at `/docs`.

## 4. Things you must check before trusting it

* **I could not compile the EA or run it in MT5 here.** The backend is covered by tests (`pytest` in `backend/`,
  18 passing, including the full ingest → analysis → alert path on SQLite). The Postgres path uses the standard
  `ON CONFLICT` upsert but was not run against a live Postgres.
* **H4 alignment / server time.** Asia = first 2 H4 candles of your *broker's* day, and the course's H4 candles
  only match brokers whose H4 boundaries match the instructor's. Compare your broker's H4 candles with the course.
* **Pip size.** Gold defaults to 1 pip = 0.10 (`PIP_OVERRIDES`). Check against your broker's digits.
* **Kill-zone times** are my conversion of the instructor's IST times to London/New York local 07:00 and 08:00. Edit `KILLZONES` in `config.py` if wrong.
* **Parts of the course are my interpretation**, all tunable in env vars: swing size for a structure break
  (`SWING_N`), which levels count as significant for storylines (A/V levels that are the extreme close within ±2 bars),
  how "newest H4 level" and the refinement are chosen, and the A/B/C setup grade (my heuristic, not the course's).
* **Not implemented** because the course didn't define them (or they are too subjective): trend lines, decision points,
  and medium-risk entries. Stop updates are advisory; apply them manually in your trading platform.
* Compare the storylines in `/api/state/XAUUSD` with ones you can mark by hand before relying on the alerts. Then forward-test on a demo account.
>>>>>>> origin/main
