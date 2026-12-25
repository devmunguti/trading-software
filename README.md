# All By Yourself University — SNR Storylines Alert System

MT5 (your PC) → **SNR_Feeder EA** → HTTPS → **FastAPI backend** → **email + httpSMS** and a private **React web desk**.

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

The React web desk provides Today, detected setups, recorded alerts, a manual journal, and read-only settings.
It is informational only: neither the frontend nor backend web routes place, modify, or cancel orders.

## Architecture and project structure

```mermaid
flowchart LR
    MT5[MT5 terminal] --> EA[MQL5 feeder]
    EA -->|closed candles and deals| API[FastAPI]
    API --> Engine[Levels, structure, storylines and setups]
    API --> DB[(SQLite locally / PostgreSQL on Render)]
    API --> Web[React web desk]
    API --> Mail[SMTP email]
    API --> SMS[httpSMS]
```

| Path | Purpose |
|---|---|
| `mql5/SNR_Feeder.mq5` | Reads closed candles and deal history from MT5 Market Watch and sends them with `X-API-Key`. |
| `backend/app/main.py` | FastAPI entry point, ingestion routes, startup and background kill-zone loop. |
| `backend/app/config.py` | Environment settings, strategy parameters and kill-zone times. |
| `backend/app/db.py` | SQLAlchemy models, database setup and candle upserts. |
| `backend/app/schemas.py` | Validated MT5 candle and deal request shapes. |
| `backend/app/service.py` | Ingestion orchestration, storyline/setup calculation, lifecycle updates and notification creation. |
| `backend/app/engine/levels.py` | Support/resistance, role flips and candle rejections. |
| `backend/app/engine/structure.py` | Swing-based market-structure breaks. |
| `backend/app/engine/storyline.py` | Monthly, weekly and daily storyline detection. |
| `backend/app/engine/setup.py` | H4/H1 confirmation setup detection, grading and expiry. |
| `backend/app/notify.py` | SMTP and httpSMS delivery. |
| `backend/app/web.py` | Cookie login, CSRF, rate limiting and authenticated web routes. |
| `frontend/src/` | React, TypeScript, Vite and TanStack Query user interface. |
| `frontend/vercel.json` | Same-origin Vercel rewrites for the Render API and SPA routes. |
| `backend/tests/` | Backend engine, API, ingestion, notification and authentication tests. |
| `frontend/src/freshness.test.ts` | Frontend feed-age logic tests. |
| `Dockerfile`, `render.yaml` | Production image build and Render Blueprint configuration. |
| `Run SNR.bat`, `Run SNR.ps1` | Optional Windows launcher for the local backend. |
| `my logo.jpeg` | Logo embedded in HTML alert emails when available. |

The main tables are `candles` (unique by symbol, timeframe and bar-open epoch),
`symbol_meta` (broker digits, pip size and last live-feed receipt), `storyline_events`,
`setups`, `alerts`, and `deals` (unique MT5 ticket, with `position_id` for partial-close
grouping). Web access adds `web_users`, `web_sessions`, `web_login_attempts`,
`deal_assignments`, and `journal_entries`. Candle, event, setup and alert rows are related
by symbol or event keys rather than database foreign keys.

The MT5 feeder authenticates with `X-API-Key`; web users authenticate separately with a
hashed password and HTTP-only session cookie. Mutating web requests require CSRF protection.
Backend timestamps are stored as epochs or UTC; MT5 candle/storyline dates remain labeled as
broker-server time until its historical timezone/DST rules are configured.

## React web app

- Single-user login is configured with `WEB_SINGLE_USER_EMAIL` and a salted PBKDF2-SHA256 hash in
  `WEB_SINGLE_USER_PASSWORD_HASH`. The backend verifies the hash; the password and MT5 `INGEST_API_KEY` are
  never included in frontend code.
- Sessions use an HTTP-only, SameSite=Lax cookie, a separate CSRF token for mutations, allowed-origin checks,
  and a persistent login limiter. Five failed attempts in 15 minutes trigger a 15-minute lockout.
- Single-user mode reuses a matching account from an existing database, or reuses the sole existing account if
  there is exactly one. When multiple accounts exist, the configured email must match one. Other accounts are
  disabled and their sessions revoked; database rows are retained. Account creation, assignment, and password
  changes are disabled in this mode.
- `WEB_AUTH_MODE=multi_user` remains available for existing deployments that still need admin/trader accounts.
- Journal P/L is user-entered and is not verified against MT5 history. Targets are estimates and setup grades are
  heuristics, not guarantees or probabilities.
- Setup TP/SL statuses are inferred from later H1 candle ranges after a modeled entry touch; they do not confirm
  that an order was placed, filled, or closed at that price.
- MT5 candle/storyline timestamps are broker-server timestamps. Until the broker IANA timezone and historical DST
  rules are known, the app labels them as raw server time. UTC-backed alert and journal timestamps are shown in
  the browser's local time.
- Feed age comes from the backend's last live (non-backfill) candle receipt timestamp. Without per-symbol sessions and a holiday calendar,
  old data is marked **possibly** stale; a weekend/holiday cannot reliably be distinguished from a feeder outage.

### Local development

Terminal 1 — backend:

```powershell
cd "C:\trading software\backend"
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env
# Set INGEST_API_KEY and WEB_SINGLE_USER_EMAIL in backend\.env.
# Generate WEB_SINGLE_USER_PASSWORD_HASH with the command below; do not put the plain password in .env.
```

Generate a salted password hash from a hidden terminal prompt:

```powershell
.\.venv\Scripts\python.exe -c "from getpass import getpass; from app.web import hash_password; print(hash_password(getpass('Password to hash: ')))"
```

Copy the printed hash into `WEB_SINGLE_USER_PASSWORD_HASH` in `backend\.env`. Keep real values in that ignored
file or deployment secret settings, never in source control. In single-user mode, the configured email/hash are
the source of truth on every startup. Existing accounts are handled as described above.

Start the backend after filling in the environment settings:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Terminal 2 — React:

```powershell
cd "C:\trading software\frontend"
npm ci
npm run dev
```

Open the URL printed by Vite (normally `http://localhost:5173`). Vite proxies `/api` to the local
FastAPI server. Run `npm test`, `npm run lint`, and `npm run build` from `frontend` to test and build.
FastAPI serves `frontend/dist` when present. Set `WEB_COOKIE_SECURE=true` behind HTTPS; local development
uses `false`.

#### Start and stop both services from Git Bash (Windows)

After completing the setup above, open Git Bash in the project root and run:

```bash
bash scripts/dev.sh start
bash scripts/dev.sh status
bash scripts/dev.sh stop
```

The launcher starts FastAPI and Vite in the background, waits for their local health checks, and writes
service logs and process IDs to the ignored `.dev-run/` folder. It stops only processes it started. If startup
fails, inspect the matching `*.stderr.log` file there. The services can also be run manually using the commands
above. If `status` reports an unmanaged listener, stop the old manually started service once from its terminal;
the launcher intentionally will not take over or stop processes it did not start.

## Deployment: Vercel frontend + Render backend

The recommended split deployment puts the React/Vite frontend on Vercel and the FastAPI service plus PostgreSQL
database on Render. The frontend calls relative `/api/...` paths. Vercel rewrites those requests to Render so
the browser sees a same-origin API; this preserves the HTTP-only, `SameSite=Lax` session and CSRF cookie flow.
The MT5 feeder continues to connect directly to Render.

### 1. Deploy the backend and database to Render

1. Push the repository to GitHub and open Render → **New → Blueprint**. Select this repository; Render reads
   [`render.yaml`](./render.yaml) and creates `snr-backend` and `snr-db`.
2. Complete the Blueprint prompts and deploy. The backend URL is normally
   `https://snr-backend.onrender.com`; use the actual service URL shown by Render if it differs.
3. In the Render service environment, set:
   - `WEB_SINGLE_USER_EMAIL` to your login email.
   - `WEB_SINGLE_USER_PASSWORD_HASH` to the PBKDF2 hash generated in the local setup instructions above.
   - `WEB_ALLOWED_ORIGINS` to your exact Vercel production origin, for example
     `https://your-project.vercel.app` (and your custom domain, if used), comma-separated with no trailing slash.
   - SMTP and httpSMS settings if you want those delivery channels.
4. Keep `WEB_COOKIE_SECURE=true`. `INGEST_API_KEY` is generated by the Blueprint; copy it to the MT5 feeder
   securely, not to Vercel or frontend code.
5. If using an existing database with multiple web accounts, configure the single-user email to match the
   account to retain. Other accounts are disabled, not deleted.
6. Verify `https://YOUR-RENDER-SERVICE.onrender.com/health` returns `{"ok":true,...}` before connecting Vercel.

The checked-in Blueprint currently specifies a **free PostgreSQL database**. Review Render's current plan,
backup, retention, and restore options and upgrade it before storing data you cannot afford to lose. The web
service is configured as `starter`; choose a plan that stays awake for reliable alert delivery. Database
migrations run at backend startup. Take a backup before deploying schema changes; do not assume an older app
version can safely run against a newer schema.

### 2. Deploy the frontend to Vercel

1. In Vercel, create a project from the same GitHub repository and set **Root Directory** to `frontend`.
2. Use the Vite defaults: install `npm ci`, build `npm run build`, output directory `dist`.
3. [`frontend/vercel.json`](./frontend/vercel.json) rewrites `/api/*` and `/health` to
   `https://snr-backend.onrender.com`, then routes other paths to the SPA entry point. If Render shows a
   different backend hostname, update those two destinations and push the change before deploying Vercel.
4. Once Vercel gives you the production domain, set that exact origin in Render's `WEB_ALLOWED_ORIGINS`
   environment variable as described above, then redeploy/restart the Render service. Add each custom domain
   explicitly. Do not use a wildcard origin. Preview deployment URLs are different origins; add an exact preview
   origin only when you intend to allow it to access the real account and data.
5. Open `https://YOUR-VERCEL-DOMAIN/login`, sign in, refresh a protected route such as `/settings`, then sign
   out. Also check `https://YOUR-VERCEL-DOMAIN/health`. Browser requests to `/api/web/...` should stay on the
   Vercel origin and be rewritten server-side.

The app uses same-origin Vercel rewrites rather than a frontend API key or cross-site browser requests. Do not
put `INGEST_API_KEY`, password hashes, or other backend secrets in Vercel `VITE_*` variables.

### 3. Connect MT5 to Render

Configure `InpBackendUrl` in the feeder as the **Render backend URL**, not the Vercel frontend URL. Allow that
Render URL under MT5 → Tools → Options → Expert Advisors → **Allow WebRequest for listed URL**. Keep
`InpApiKey` equal to the Render `INGEST_API_KEY`.

### Rollback

1. For a frontend-only issue, use Vercel's Deployments page to promote the last known-good deployment.
2. For a backend issue, use Render's deployment history to redeploy the last known-good image, then verify
   `/health`, login, and MT5 ingestion.
3. Before deploying migrations, take a database backup and confirm it can be restored. Because migrations run
   at startup and some historical migrations are irreversible, rolling back backend code alone may not roll
   back the schema. Restore a database backup only after considering that changes since that backup may be lost;
   do not run an Alembic downgrade blindly.
4. After rollback, recheck Vercel login/session behavior, alert delivery, and the feeder connection. No deployment
   or rollback is performed by these instructions.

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
   The EA monitors all symbols currently selected in MT5 Market Watch; symbol selection is not
   configured through an `InpSymbols` input.
4. On first start it uploads history (no alerts), then sends each newly closed bar. Check the *Experts* tab.
   Use `InpResendAll=true` for one start if you ever need to re-upload everything.
5. Keep the PC and MT5 running. WebRequest does not work in the Strategy Tester.

## 3. API access

The existing `/api/ingest/*`, `/api/state/*`, `/api/setups`, `/api/alerts`, `/api/symbols`, and
`/api/debug/*` routes keep their `X-API-Key` authentication. `/health` remains public.

The web app uses a separate cookie-authenticated API: `/api/web/login`, `/api/web/session`,
`/api/web/logout`, `/api/web/symbols`, `/api/web/state/{symbol}`, `/api/web/setups`,
`/api/web/alerts`, and `/api/web/journal`. Mutating web requests require a CSRF token. Legacy deal, user, and
assignment routes remain for multi-user mode; user creation, assignment, and password changes are disabled in
single-user mode. Interactive docs remain available at `/docs`.

## 4. Things you must check before trusting it

* **I could not compile the EA or run it in MT5 here.** The backend tests (`pytest` in `backend/`)
  cover the ingest → analysis → alert path on SQLite, web authentication, role isolation, deal assignment,
  and journal privacy. The Postgres path uses the standard
  `ON CONFLICT` upsert but was not run against a live Postgres.
* **Broker timezone and holiday calendar.** The feeder sends candle timestamps and the current server UTC offset,
  but not an IANA timezone, historical DST offsets, or per-symbol trading/holiday sessions. Broker-derived web
  times therefore remain labeled server time, and stale status is only marked as possible because market closures
  cannot be determined from the current data contract.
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
* **Web login operations:** there is no password-reset flow. In single-user mode, update the encoded hash in the
  environment and restart/redeploy to change the password.
