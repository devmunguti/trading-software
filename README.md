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
