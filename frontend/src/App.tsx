import { useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import {
  Link,
  Navigate,
  NavLink,
  Outlet,
  Route,
  Routes,
  useLocation,
  useNavigate,
  useOutletContext,
} from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from './api'
import type { JournalEntry, JournalWrite, Setup, Snapshot, SymbolMeta, SystemAlert, WebUser } from './api'
import { getFeedFreshness } from './freshness'
import './App.css'

type ProtectedContext = { user: WebUser }
type DeskContext = ProtectedContext & {
  symbol: string
  setSymbol: (symbol: string) => void
  symbols: SymbolMeta[]
  symbolsLoading: boolean
}

const pages = [
  { to: '/', label: 'Today', short: 'TD', end: true },
  { to: '/setups', label: 'Setups', short: 'ST' },
  { to: '/alerts', label: 'Alerts', short: 'AL' },
  { to: '/journal', label: 'Journal', short: 'JR' },
  { to: '/settings', label: 'Settings', short: 'SE' },
]

function messageOf(error: unknown): string {
  if (error instanceof Error) return error.message
  return 'An unexpected error occurred.'
}

function formatPrice(value: number | null | undefined, digits = 5): string {
  return value == null
    ? '—'
    : value.toLocaleString(undefined, {
      minimumFractionDigits: Math.min(digits, 8),
      maximumFractionDigits: Math.min(digits, 8),
    })
}

function formatLocalTime(value: string | null | undefined): string {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? '—'
    : new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(date)
}

function formatAge(minutes: number): string {
  if (minutes < 60) return `${minutes} min`
  const hours = Math.floor(minutes / 60)
  const remainingMinutes = minutes % 60
  return remainingMinutes ? `${hours} hr ${remainingMinutes} min` : `${hours} hr`
}

function directionClass(direction?: string): string {
  if (direction === 'bullish' || direction === 'buy') return 'positive'
  if (direction === 'bearish' || direction === 'sell') return 'negative'
  return 'neutral'
}

function setupStatusLabel(status: string): string {
  if (status === 'armed') return 'Waiting for entry'
  if (status === 'touched') return 'Entry touched · fill unconfirmed'
  if (status === 'tp') return 'Simulated target touch'
  if (status === 'sl') return 'Simulated stop touch'
  if (status === 'expired') return 'Expired without entry touch'
  return status
}

function localInputValue(timestamp = Date.now()): string {
  const local = new Date(timestamp - new Date(timestamp).getTimezoneOffset() * 60_000)
  return local.toISOString().slice(0, 16)
}

function localInputToIso(value: string): string {
  const date = new Date(value)
  if (!value || Number.isNaN(date.getTime())) throw new Error('Enter a valid date and time.')
  return date.toISOString()
}

function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<ProtectedRoute />}>
        <Route element={<DeskLayout />}>
          <Route index element={<TodayPage />} />
          <Route path="setups" element={<SetupsPage />} />
          <Route path="alerts" element={<AlertsPage />} />
          <Route path="journal" element={<JournalPage />} />
          <Route path="settings" element={<SettingsPage />} />
        </Route>
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

function ProtectedRoute() {
  const session = useQuery({ queryKey: ['session'], queryFn: api.session, retry: false })
  const location = useLocation()
  if (session.isPending) return <LoadingScreen label="Checking your secure session…" />
  if (session.isError) {
    return <StatusScreen title="Unable to reach the backend" detail={messageOf(session.error)}
      action={<button className="secondary-button" onClick={() => void session.refetch()}>Try again</button>} />
  }
  if (!session.data.user) return <Navigate to="/login" replace state={{ from: location }} />
  return <Outlet context={{ user: session.data.user } satisfies ProtectedContext} />
}

function LoginPage() {
  const session = useQuery({ queryKey: ['session'], queryFn: api.session, retry: false })
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const location = useLocation()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const mutation = useMutation({
    mutationFn: async () => {
      await api.login(email, password)
      return api.session()
    },
    onSuccess: (result) => {
      queryClient.setQueryData(['session'], result)
      const destination = (location.state as { from?: { pathname?: string } } | null)?.from?.pathname ?? '/'
      navigate(destination, { replace: true })
    },
  })

  if (session.data?.user) return <Navigate to="/" replace />
  return (
    <main className="login-screen">
      <section className="login-card">
        <Brand />
        <p className="eyebrow">PRIVATE MARKET WORKSPACE</p>
        <h1>Welcome back</h1>
        <p className="muted">Sign in to review your market storylines and trading journal.</p>
        {mutation.isError && <ErrorBanner message={messageOf(mutation.error)} />}
        <form className="stack-form" onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault()
          mutation.mutate()
        }}>
          <label>Email address
            <input autoComplete="username" type="email" required maxLength={254}
              value={email} onChange={(event) => setEmail(event.target.value)} />
          </label>
          <label>Password
            <input autoComplete="current-password" type="password" required maxLength={256}
              value={password} onChange={(event) => setPassword(event.target.value)} />
          </label>
          <button className="primary-button full-width" disabled={mutation.isPending}>
            {mutation.isPending ? 'Signing in…' : 'Sign in'}
          </button>
        </form>
        <p className="login-footnote">Private single-user access. Credentials are checked by the backend; no API key is sent to this app.</p>
      </section>
    </main>
  )
}

function DeskLayout() {
  const { user } = useOutletContext<ProtectedContext>()
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const [symbol, setSymbol] = useState('')
  const symbolsQuery = useQuery({
    queryKey: ['symbols'],
    queryFn: api.symbols,
    refetchInterval: 60_000,
  })
  const symbols = symbolsQuery.data ?? []
  const selectedSymbol = symbols.some((item) => item.symbol === symbol) ? symbol : symbols[0]?.symbol ?? ''

  const logout = useMutation({
    mutationFn: api.logout,
    onSuccess: () => {
      queryClient.clear()
      queryClient.setQueryData(['session'], { user: null })
      navigate('/login', { replace: true })
    },
  })
  const context: DeskContext = {
    user,
    symbol: selectedSymbol,
    setSymbol,
    symbols,
    symbolsLoading: symbolsQuery.isPending,
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <Link className="brand" to="/"><Brand /></Link>
        <p className="sidebar-label">WORKSPACE</p>
        <nav className="main-nav" aria-label="Main navigation">
          {pages.map((page) => (
            <NavLink key={page.to} end={page.end} to={page.to}
              className={({ isActive }) => `nav-item${isActive ? ' active' : ''}`}>
              <span className="nav-short">{page.short}</span><span>{page.label}</span>
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <span className="connection-indicator"><span /> Web session active</span>
          <p className="sidebar-note">Analysis only. Orders are never placed, modified, or cancelled here.</p>
        </div>
      </aside>

      <div className="main-column">
        <header className="topbar">
          <Link className="mobile-brand" to="/"><Brand /></Link>
          <div className="topbar-right">
            <label className="symbol-picker">
              <span>MARKET</span>
              <select aria-label="Select market symbol" value={selectedSymbol}
                onChange={(event) => setSymbol(event.target.value)} disabled={!symbols.length}>
                {symbols.length === 0 && <option value="">{symbolsQuery.isPending ? 'Loading…' : 'No symbols'}</option>}
                {symbols.map((item) => <option key={item.symbol} value={item.symbol}>{item.symbol}</option>)}
              </select>
            </label>
            <button className="icon-button" aria-label="Refresh data" title="Refresh data"
              onClick={() => void queryClient.invalidateQueries()}>↻</button>
            <div className="user-chip"><span className="avatar">{user.email[0]?.toUpperCase()}</span>
              <span className="user-chip-name">{user.email}</span></div>
            <button className="quiet-button" disabled={logout.isPending} onClick={() => logout.mutate()}>
              {logout.isPending ? 'Signing out…' : 'Sign out'}
            </button>
          </div>
        </header>

        <main className="content">
          {symbolsQuery.isError && <ErrorBanner message={`Could not load symbols: ${messageOf(symbolsQuery.error)}`} />}
          {logout.isError && <ErrorBanner message={messageOf(logout.error)} />}
          <Outlet context={context} />
          <footer className="disclaimer">
            <span className="disclaimer-icon">i</span>
            <p>Informational analysis only. Targets are estimates and grades are heuristics, not guarantees.
              Review every signal yourself. This system never places, modifies, or cancels orders.</p>
          </footer>
        </main>
      </div>
    </div>
  )
}

function useDesk(): DeskContext {
  return useOutletContext<DeskContext>()
}

function PageHeading({ title, subtitle, refreshing = false }: {
  title: string
  subtitle: string
  refreshing?: boolean
}) {
  return (
    <div className="page-heading">
      <div><p className="eyebrow">SNR STORYLINES / {title.toUpperCase()}</p>
        <h1>{title}</h1><p className="page-subtitle">{subtitle}</p></div>
      {refreshing && <span className="refresh-state">Updating…</span>}
    </div>
  )
}

function TodayPage() {
  const { symbol, symbols } = useDesk()
  const selected = symbols.find((item) => item.symbol === symbol)
  const state = useQuery({
    queryKey: ['state', symbol],
    queryFn: () => api.state(symbol),
    enabled: Boolean(symbol),
    refetchInterval: 60_000,
  })
  const setups = useQuery({
    queryKey: ['setups', symbol],
    queryFn: () => api.setups(symbol),
    enabled: Boolean(symbol),
    refetchInterval: 60_000,
  })
  const alerts = useQuery({ queryKey: ['alerts'], queryFn: api.alerts, refetchInterval: 60_000 })

  const error = state.error ?? setups.error ?? alerts.error
  return (
    <>
      <PageHeading title="Today" subtitle="A quick view of completed-candle market context and recent signals."
        refreshing={state.isFetching || setups.isFetching || alerts.isFetching} />
      {error && <ErrorBanner message={messageOf(error)} />}
      {!symbols.length
        ? <EmptyState title="Waiting for MT5 data" detail="The backend has not registered any Market Watch symbols yet." />
        : state.isPending
          ? <LoadingPanel label={`Loading ${symbol} market context…`} />
          : state.data
            ? <div className="page-stack">
              <FeedFreshness symbol={selected} />
              <StorylineCards snapshot={state.data} digits={selected?.digits ?? 5} />
              <section className="alignment-panel">
                <div className="alignment-icon">↗</div>
                <div><span className="eyebrow">TIMEFRAME ALIGNMENT</span>
                  <strong>{state.data.alignment}</strong></div>
                <div className="alignment-price"><span>LAST COMPLETED H1 CLOSE</span>
                  <strong>{formatPrice(state.data.price, selected?.digits)}</strong>
                  <small>This is not a live quote</small></div>
              </section>
              <div className="dashboard-columns">
                <section className="panel">
                  <PanelHeading title="Market guidance" subtitle="Context derived from daily and weekly storylines" />
                  {state.data.guidance.length
                    ? <ul className="guidance-list">{state.data.guidance.map((line) => <li key={line}>{line}</li>)}</ul>
                    : <EmptyState title="No guidance available" detail="More completed candles may be needed." />}
                  {state.data.pd && <div className="previous-day">
                    <span>Previous completed D1 range</span>
                    <strong>H {formatPrice(state.data.pd.high, selected?.digits)} <i>/</i> L {formatPrice(state.data.pd.low, selected?.digits)}</strong>
                    <small className="server-time-note">Broker server time: {state.data.pd.day}</small>
                  </div>}
                </section>
                <section className="panel">
                  <PanelHeading title="Nearby levels" subtitle="Backend-detected levels around the last completed close" />
                  <LevelList snapshot={state.data} digits={selected?.digits ?? 5} />
                </section>
              </div>
              <div className="dashboard-columns">
                <section className="panel">
                  <PanelHeading title="Recent setup candidates" subtitle="Nothing is executed by this system" />
                  {setups.data?.length
                    ? <div className="compact-list">{setups.data.slice(0, 5).map((item) =>
                      <SetupSummary key={item.id} setup={item} digits={selected?.digits ?? 5} />)}</div>
                    : setups.isPending
                      ? <LoadingPanel label="Loading setup candidates…" />
                      : <EmptyState title="No recent setups" detail="Candidates appear after a qualifying H4 close." />}
                  <p className="micro-note">Targets are estimates; grades are heuristics, not probabilities.</p>
                </section>
                <section className="panel">
                  <PanelHeading title="Recent alerts" subtitle="Backend-recorded storyline and setup events" />
                  {alerts.data?.length
                    ? <AlertList alerts={alerts.data.slice(0, 5)} compact />
                    : alerts.isPending
                      ? <LoadingPanel label="Loading alerts…" />
                      : <EmptyState title="No alerts yet" detail="New backend alerts will appear here." />}
                </section>
              </div>
            </div>
            : <EmptyState title="Market context unavailable" detail="The backend has not returned a snapshot for this symbol." />}
    </>
  )
}

function StorylineCards({ snapshot, digits }: { snapshot: Snapshot; digits: number }) {
  return (
    <section className="storyline-grid" aria-label="Active storylines">
      {([
        ['MN1', 'MONTHLY'],
        ['W1', 'WEEKLY'],
        ['D1', 'DAILY'],
      ] as const).map(([key, label]) => {
        const event = snapshot.storylines[key]
        return (
          <article className="story-card" key={key}>
            <div className="card-topline"><span>{label} STORYLINE</span><span className="timeframe-tag">{key}</span></div>
            {event ? <>
              <div className={`story-direction ${directionClass(event.direction)}`}>
                <span className="direction-dot" />{event.direction}
              </div>
              <div className="story-level">{formatPrice(event.level, digits)}<small>reference level</small></div>
              <div className="story-foot"><span>Server time · {event.since}</span><span>{event.strength} break</span></div>
            </> : <div className="no-story">No active storyline identified</div>}
          </article>
        )
      })}
    </section>
  )
}

function LevelList({ snapshot, digits }: { snapshot: Snapshot; digits: number }) {
  const levels = snapshot.levels
  return Object.keys(levels).length
    ? <div className="level-list">{['W1', 'D1', 'H4'].map((timeframe) => {
      const item = levels[timeframe]
      if (!item) return null
      return <div className="level-row" key={timeframe}>
        <span className="timeframe-tag">{timeframe}</span>
        <div><small>RESISTANCE</small><strong className="negative-text">
          {item.resistance.map((price) => formatPrice(price, digits)).join(' · ') || '—'}</strong></div>
        <div><small>SUPPORT</small><strong className="positive-text">
          {item.support.map((price) => formatPrice(price, digits)).join(' · ') || '—'}</strong></div>
      </div>
    })}</div>
    : <EmptyState title="No levels to display" detail="More completed candles may be needed." />
}

function FeedFreshness({ symbol }: { symbol: SymbolMeta | undefined }) {
  const freshness = getFeedFreshness(symbol?.last_live_received_at)
  if (freshness.status === 'unknown') {
    return <div className="warning-banner" role="status">
      Freshness is unknown: the backend has not provided a valid feed receipt time.
    </div>
  }
  const lastReceived = formatLocalTime(symbol?.last_live_received_at)
  return (
    <div className={freshness.status === 'possible-stale' ? 'warning-banner' : 'freshness-strip'}
      role={freshness.status === 'possible-stale' ? 'alert' : 'status'}>
      <strong>{freshness.status === 'possible-stale' ? 'Possible stale feed' : 'Feed recently received'}</strong>
      <span>Last live candle upload {formatAge(freshness.ageMinutes)} ago ({lastReceived}, your local time).</span>
      {freshness.status === 'possible-stale' && <span>
        A weekend or market holiday may explain the gap. No per-symbol market calendar is configured, so verify the feed in MT5 before treating this as stale.
      </span>}
    </div>
  )
}

function SetupsPage() {
  const { symbol, symbols } = useDesk()
  const selected = symbols.find((item) => item.symbol === symbol)
  const setups = useQuery({
    queryKey: ['setups', symbol],
    queryFn: () => api.setups(symbol),
    enabled: Boolean(symbol),
    refetchInterval: 60_000,
  })
  return (
    <>
      <PageHeading title="Setups" subtitle="Backend-detected H4/H1 candidates. These are informational levels, not orders."
        refreshing={setups.isFetching} />
      {setups.isError && <ErrorBanner message={messageOf(setups.error)} />}
      <section className="panel">
        <PanelHeading title={`Confirmation candidates · ${symbol || 'No market selected'}`}
          subtitle="The backend's existing setup detector decides which rows appear." />
        <div className="inline-warning">Entry, stop, target, and risk/reward are estimates. Grades are heuristics, not guarantees.</div>
        {setups.isPending
          ? <LoadingPanel label="Loading setup candidates…" />
          : setups.data?.length
            ? <div className="setup-grid">{setups.data.map((setup) =>
              <SetupCard key={setup.id} setup={setup} digits={selected?.digits ?? 5} />)}</div>
            : <EmptyState title="No setup candidates" detail="A candidate appears only when the existing H4/H1 checks pass." />}
      </section>
    </>
  )
}

function SetupSummary({ setup, digits }: { setup: Setup; digits: number }) {
  return (
    <div className="compact-row">
      <span className={`side-pill ${directionClass(setup.side)}`}>{setup.side}</span>
      <div className="compact-main"><strong>{setup.symbol} · Entry {formatPrice(setup.entry, digits)}</strong>
        <small>Stop {formatPrice(setup.sl, digits)} · Target estimate {formatPrice(setup.tp, digits)}</small></div>
      <span className="grade-pill">Grade {setup.grade}</span>
    </div>
  )
}

function SetupCard({ setup, digits }: { setup: Setup; digits: number }) {
  return (
    <article className="setup-card">
      <div className="setup-card-head">
        <span className={`side-pill ${directionClass(setup.side)}`}>{setup.side}</span>
        <strong>{setup.symbol}</strong>
        <span className={`status-pill ${setup.status}`}>{setupStatusLabel(setup.status)}</span>
      </div>
      <dl className="setup-values">
        <div><dt>Entry estimate</dt><dd>{formatPrice(setup.entry, digits)}</dd></div>
        <div><dt>Stop estimate</dt><dd>{formatPrice(setup.sl, digits)}</dd></div>
        <div><dt>Target estimate</dt><dd>{formatPrice(setup.tp, digits)}</dd></div>
        <div><dt>Risk/reward estimate</dt><dd>{setup.rr.toFixed(2)}R</dd></div>
        <div><dt>Grade heuristic</dt><dd>{setup.grade}</dd></div>
      </dl>
      <p className="setup-reason">{setup.detail.setup?.tp_note ?? 'Confirmation rules matched'}.
        Status is tracked from candle prices; no order execution or fill is confirmed.</p>
      {setup.detail.setup?.tags?.length
        ? <div className="tag-list">{setup.detail.setup.tags.map((tag) => <span key={tag}>{tag}</span>)}</div>
        : null}
    </article>
  )
}

function AlertsPage() {
  const alerts = useQuery({ queryKey: ['alerts'], queryFn: api.alerts, refetchInterval: 60_000 })
  return (
    <>
      <PageHeading title="Alerts" subtitle="Recent storyline and setup events recorded by the backend."
        refreshing={alerts.isFetching} />
      {alerts.isError && <ErrorBanner message={messageOf(alerts.error)} />}
      <section className="panel">
        <PanelHeading title="Alert history" subtitle="Email and SMS delivery rules remain managed by backend environment settings." />
        {alerts.isPending
          ? <LoadingPanel label="Loading alert history…" />
          : alerts.data?.length
            ? <AlertList alerts={alerts.data} />
            : <EmptyState title="No alerts yet" detail="Alerts will appear here after the backend records a qualifying event." />}
      </section>
    </>
  )
}

function AlertList({ alerts, compact = false }: { alerts: SystemAlert[]; compact?: boolean }) {
  return (
    <div className={compact ? 'alert-list compact-alert-list' : 'alert-list'}>
      {alerts.map((alert) => (
        <article className="alert-row" key={alert.id}>
          <span className={`alert-marker ${alert.kind}`} />
          <div className="alert-copy">
            <div className="alert-title-row"><strong>{alert.title}</strong>
              <span className="alert-symbol">{alert.symbol || 'System'}</span></div>
            {!compact && <p>{alert.body}</p>}
            <small>{alert.kind} · {formatLocalTime(alert.created_at)} local time</small>
          </div>
        </article>
      ))}
    </div>
  )
}

function JournalPage() {
  const queryClient = useQueryClient()
  const entries = useQuery({ queryKey: ['journal'], queryFn: api.journal })
  const [openedAt, setOpenedAt] = useState(localInputValue)
  const [formError, setFormError] = useState('')
  const createEntry = useMutation({
    mutationFn: api.createJournal,
    onSuccess: async () => {
      setFormError('')
      setOpenedAt(localInputValue())
      await queryClient.invalidateQueries({ queryKey: ['journal'] })
    },
    onError: (error: unknown) => setFormError(messageOf(error)),
  })
  const deleteEntry = useMutation({
    mutationFn: api.deleteJournal,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['journal'] }),
  })

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const value = (name: string) => String(form.get(name) ?? '').trim()
    const optionalNumber = (name: string): number | null => value(name) ? Number(value(name)) : null
    try {
      const closedAt = value('closed_at')
      const payload: JournalWrite = {
        symbol: value('symbol').toUpperCase(),
        side: value('side') as 'buy' | 'sell',
        opened_at: localInputToIso(openedAt),
        closed_at: closedAt ? localInputToIso(closedAt) : null,
        entry_price: Number(value('entry_price')),
        stop_loss: optionalNumber('stop_loss'),
        take_profit: optionalNumber('take_profit'),
        exit_price: optionalNumber('exit_price'),
        profit: optionalNumber('profit'),
        notes: value('notes'),
      }
      setFormError('')
      createEntry.mutate(payload)
      event.currentTarget.reset()
    } catch (error) {
      setFormError(messageOf(error))
    }
  }

  return (
    <>
      <PageHeading title="Journal" subtitle="Record your own notes. These entries remain separate from imported MT5 deals."
        refreshing={entries.isFetching} />
      {entries.isError && <ErrorBanner message={messageOf(entries.error)} />}
      {formError && <ErrorBanner message={formError} />}
      {deleteEntry.isError && <ErrorBanner message={messageOf(deleteEntry.error)} />}
      <section className="panel">
        <PanelHeading title="Record a trade note" subtitle="Entered values and outcomes are self-reported, not verified by the system." />
        <form className="journal-form" onSubmit={submit}>
          <label>Symbol<input name="symbol" required maxLength={32} placeholder="XAUUSD" /></label>
          <label>Side<select name="side"><option value="buy">Buy</option><option value="sell">Sell</option></select></label>
          <label>Opened at · your local time<input name="opened_at" type="datetime-local" required value={openedAt}
            onChange={(event) => setOpenedAt(event.target.value)} /></label>
          <label>Closed at · your local time<input name="closed_at" type="datetime-local" /></label>
          <label>Entry price<input name="entry_price" type="number" step="any" min="0.00000001" required /></label>
          <label>Stop loss<input name="stop_loss" type="number" step="any" min="0.00000001" /></label>
          <label>Target estimate<input name="take_profit" type="number" step="any" min="0.00000001" /></label>
          <label>Exit price<input name="exit_price" type="number" step="any" min="0.00000001" /></label>
          <label>Self-reported P/L<input name="profit" type="number" step="any" /></label>
          <label className="journal-notes">Notes<textarea name="notes" rows={3} maxLength={4000}
            placeholder="What did you observe? What would you change next time?" /></label>
          <div className="form-actions"><button className="primary-button" disabled={createEntry.isPending}>
            {createEntry.isPending ? 'Saving…' : 'Save journal entry'}</button></div>
        </form>
      </section>
      <section className="panel">
        <PanelHeading title="Journal entries" subtitle="Times are converted from stored UTC to your browser's local time." />
        {entries.isPending
          ? <LoadingPanel label="Loading journal entries…" />
          : entries.data?.length
            ? <div className="journal-list">{entries.data.map((entry) =>
              <JournalCard key={entry.id} entry={entry} onDelete={() => {
                if (window.confirm(`Delete the journal entry for ${entry.symbol}?`)) deleteEntry.mutate(entry.id)
              }} deleting={deleteEntry.isPending} />)}</div>
            : <EmptyState title="No journal entries yet" detail="Your notes will appear here after you save an entry." />}
      </section>
    </>
  )
}

function JournalCard({ entry, onDelete, deleting }: {
  entry: JournalEntry
  onDelete: () => void
  deleting: boolean
}) {
  return (
    <article className="journal-card">
      <div className="journal-card-head">
        <div><strong>{entry.symbol}</strong><span className={`table-sub ${directionClass(entry.side)}`}>{entry.side}</span></div>
        <button className="text-button danger-text" disabled={deleting} onClick={onDelete}>Delete</button>
      </div>
      <dl className="journal-values">
        <div><dt>Opened</dt><dd>{formatLocalTime(entry.opened_at)}</dd></div>
        <div><dt>Closed</dt><dd>{formatLocalTime(entry.closed_at)}</dd></div>
        <div><dt>Entry / exit</dt><dd>{formatPrice(entry.entry_price)} / {formatPrice(entry.exit_price)}</dd></div>
        <div><dt>Stop / target estimate</dt><dd>{formatPrice(entry.stop_loss)} / {formatPrice(entry.take_profit)}</dd></div>
        <div><dt>Self-reported P/L</dt><dd>{entry.profit == null ? '—' : entry.profit.toFixed(2)}</dd></div>
      </dl>
      {entry.notes && <p className="journal-notes-text">{entry.notes}</p>}
    </article>
  )
}

function SettingsPage() {
  const { user, symbols } = useDesk()
  const localTimeZone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'Unavailable'
  return (
    <>
      <PageHeading title="Settings" subtitle="Read-only account, data, and time-zone information." />
      <div className="settings-grid">
        <section className="panel settings-card">
          <PanelHeading title="Account" subtitle="Single-user access" />
          <dl className="settings-values">
            <div><dt>Signed-in account</dt><dd>{user.email}</dd></div>
            <div><dt>Authentication</dt><dd>Environment-configured password hash</dd></div>
            <div><dt>Password changes</dt><dd>Update the deployment environment hash</dd></div>
          </dl>
        </section>
        <section className="panel settings-card">
          <PanelHeading title="Time display" subtitle="Times use explicit source labels" />
          <dl className="settings-values">
            <div><dt>Your browser time zone</dt><dd>{localTimeZone}</dd></div>
            <div><dt>Broker time zone</dt><dd>Not configured</dd></div>
          </dl>
          <p className="settings-note">UTC-backed alert and journal dates are shown in your local time. MT5 candle/storyline timestamps remain labeled as raw broker server time because the broker's historical DST rules are unknown.</p>
        </section>
        <section className="panel settings-card">
          <PanelHeading title="Market data freshness" subtitle="MT5 closed-candle feed" />
          <p className="settings-note">The app shows the last live candle upload time (historical backfills do not refresh it) and marks old data as possibly stale. No per-symbol trading-session or holiday calendar is configured, so weekend and holiday gaps cannot be classified reliably.</p>
        </section>
        <section className="panel settings-card">
          <PanelHeading title="Alert delivery" subtitle="Backend-managed configuration" />
          <p className="settings-note">Email/SMS channels and alert rules are controlled by backend environment settings. This page does not change alert behavior or strategy parameters.</p>
        </section>
      </div>
      <section className="panel">
        <PanelHeading title="Watched symbols" subtitle="Live list from the authenticated backend API" />
        {symbols.length
          ? <div className="table-wrap"><table>
            <thead><tr><th>Symbol</th><th>Digits</th><th>Pip size</th><th>Last data received</th></tr></thead>
            <tbody>{symbols.map((item) => (
              <tr key={item.symbol}>
                <td><strong>{item.symbol}</strong></td>
                <td>{item.digits}</td>
                <td>{formatPrice(item.pip, item.digits)}</td>
                <td>{formatLocalTime(item.last_live_received_at)} local time</td>
              </tr>
            ))}</tbody>
          </table></div>
          : <EmptyState title="No symbols registered" detail="Symbols appear after the MT5 feeder sends candle data." />}
      </section>
    </>
  )
}

function PanelHeading({ title, subtitle }: { title: string; subtitle?: string }) {
  return <div className="panel-heading"><div><h2>{title}</h2>{subtitle && <p>{subtitle}</p>}</div></div>
}

function EmptyState({ title, detail }: { title: string; detail: string }) {
  return <div className="empty-state"><span className="empty-mark">—</span>
    <strong>{title}</strong><p>{detail}</p></div>
}

function ErrorBanner({ message }: { message: string }) {
  return <div className="error-banner" role="alert">{message}</div>
}

function LoadingPanel({ label }: { label: string }) {
  return <div className="loading-panel" role="status"><span className="spinner" />{label}</div>
}

function LoadingScreen({ label }: { label: string }) {
  return <main className="center-screen"><LoadingPanel label={label} /></main>
}

function StatusScreen({ title, detail, action }: { title: string; detail: string; action?: ReactNode }) {
  return <main className="center-screen"><section className="status-card">
    <Brand /><h1>{title}</h1><p>{detail}</p>{action}</section></main>
}

function Brand() {
  return <span className="brand-content"><span className="brand-mark">S</span>
    <span><strong>SNR</strong><small>STORYLINES DESK</small></span></span>
}

export default App
