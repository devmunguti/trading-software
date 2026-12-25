import { lazy, Suspense, useEffect, useState } from 'react'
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
  useParams,
} from 'react-router-dom'
import { useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from './api'
import type {
  AlertRuleWrite, JournalEntry, JournalWrite, MarketSchedule, Setup, Snapshot,
  StorylineLifecycle, SymbolMeta, SystemAlert, WebUser,
} from './api'
import {
  brokerTimeToUtcSeconds, expirySecondsRemaining, sortByAttention, symbolAttention,
} from './deskLogic'
import abyUniversityLogo from './assets/abyu-mark.png'
import './App.css'

const CandleChart = lazy(() => import('./CandleChart').then((module) => ({ default: module.CandleChart })))

type ProtectedContext = { user: WebUser }
type DeskContext = ProtectedContext & {
  symbol: string
  setSymbol: (symbol: string) => void
  symbols: SymbolMeta[]
  symbolsLoading: boolean
}

const pages = [
  { to: '/', label: 'Today', icon: 'today' },
  { to: '/setups', label: 'Setups', icon: 'setups' },
  { to: '/alerts', label: 'Alerts', icon: 'alerts' },
  { to: '/journal', label: 'Journal', icon: 'journal' },
  { to: '/settings', label: 'Settings', icon: 'settings' },
] as const

type PageIconName = (typeof pages)[number]['icon']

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
        <Route path="symbols/:symbol" element={<SymbolPage />} />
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
  const [passwordVisible, setPasswordVisible] = useState(false)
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
      <section className="login-brand-panel">
        <Brand />
        <p className="eyebrow">PRIVATE MARKET WORKSPACE</p>
        <h2>Follow the levels.<br />See the whole story.</h2>
        <p className="login-brand-copy">
          Track support and resistance, receive alerts, and review your decisions in one place.
        </p>
        <div className="login-security-note">
          <strong>Alerts only · No trade execution</strong>
          <p>Market data and journal activity stay in your private workspace.</p>
        </div>
      </section>
      <section className="login-card">
        <h1>Welcome back</h1>
        <p className="muted">Sign in to All By Yourself University.</p>
        {mutation.isError && <ErrorBanner message={messageOf(mutation.error)} />}
        <form className="stack-form" onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault()
          mutation.mutate()
        }}>
          <div className="login-field">
            <label htmlFor="login-email">Email address</label>
            <input id="login-email" autoComplete="username" type="email" required maxLength={254}
              value={email} onChange={(event) => setEmail(event.target.value)} />
          </div>
          <div className="login-field">
            <label htmlFor="login-password">Password</label>
            <div className="password-field">
              <input id="login-password" autoComplete="current-password"
                type={passwordVisible ? 'text' : 'password'} required maxLength={256}
                value={password} onChange={(event) => setPassword(event.target.value)} />
              <button className="password-toggle" type="button" aria-controls="login-password"
                aria-pressed={passwordVisible}
                aria-label={passwordVisible ? 'Hide password' : 'Show password'}
                onClick={() => setPasswordVisible((visible) => !visible)}>
                {passwordVisible ? 'Hide' : 'Show'}
              </button>
            </div>
          </div>
          <button className="primary-button full-width" disabled={mutation.isPending}>
            {mutation.isPending ? 'Signing in…' : 'Sign in'}
          </button>
        </form>
        <p className="login-footnote">Private access. Your credentials are checked securely by the backend.</p>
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
            <NavLink key={page.to} end={page.to === '/'} to={page.to}
              className={({ isActive }) => `nav-item${isActive ? ' active' : ''}`}>
              <PageIcon name={page.icon} /><span>{page.label}</span>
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
      <div><p className="eyebrow">ALL BY YOURSELF UNIVERSITY / {title.toUpperCase()}</p>
        <h1>{title}</h1><p className="page-subtitle">{subtitle}</p></div>
      {refreshing && <span className="refresh-state">Updating…</span>}
    </div>
  )
}

function TodayPage() {
  const { symbol, symbols } = useDesk()
  const selected = symbols.find((item) => item.symbol === symbol)
  const quotes = useQuery({ queryKey: ['quotes'], queryFn: api.quotes, refetchInterval: 30_000 })
  const symbolStates = useQueries({
    queries: symbols.map((item) => ({
      queryKey: ['state', item.symbol],
      queryFn: () => api.state(item.symbol),
      refetchInterval: 60_000,
    })),
  })
  const symbolSetups = useQueries({
    queries: symbols.map((item) => ({
      queryKey: ['setups', item.symbol],
      queryFn: () => api.setups(item.symbol),
      refetchInterval: 60_000,
    })),
  })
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
  const attentionCards = sortByAttention(symbols.map((item, index) => ({
    meta: item,
    state: symbolStates[index]?.data,
    setups: symbolSetups[index]?.data ?? [],
    quote: quotes.data?.find((quote) => quote.symbol === item.symbol),
    loading: symbolStates[index]?.isPending ?? true,
    failed: symbolStates[index]?.isError ?? false,
  })), (item) => symbolAttention(item.setups))
  return (
    <>
      <PageHeading title="Today" subtitle="A quick view of completed-candle market context and recent signals."
        refreshing={state.isFetching || setups.isFetching || alerts.isFetching} />
      {error && <ErrorBanner message={messageOf(error)} />}
      {!symbols.length
        ? <EmptyState title="Waiting for MT5 data" detail="The backend has not registered any Market Watch symbols yet." />
        : <div className="page-stack">
          <section className="symbol-overview-grid" aria-label="Market overview by symbol">
            {attentionCards.map((item) => {
              const status = symbolAttention(item.setups)
              return (
                <Link className="symbol-overview-card" key={item.meta.symbol}
                  to={`/symbols/${encodeURIComponent(item.meta.symbol)}`}>
                  <div className="symbol-overview-head">
                    <strong>{item.meta.symbol}</strong>
                    <span className={`attention-pill ${status.replace(' ', '-')}`}>{status}</span>
                  </div>
                  {item.failed
                    ? <span className="muted">Market context unavailable</span>
                    : item.loading
                      ? <span className="muted">Loading timeframe bias…</span>
                      : <div className="symbol-bias-row">
                        {([
                          ['MN1', 'Monthly'],
                          ['W1', 'Weekly'],
                          ['D1', 'Daily'],
                        ] as const).map(([tf, label]) => {
                          const direction = item.state?.storylines[tf]?.direction
                          return <span key={tf}>{label}<strong className={direction ? directionClass(direction) : 'neutral'}>
                            {direction ?? 'Unknown'}</strong></span>
                        })}
                      </div>}
                  <div className="symbol-overview-foot">
                    <span>{item.state?.alignment ?? 'Alignment not available'}</span>
                    <span>{item.setups.length} system setup{item.setups.length === 1 ? '' : 's'}</span>
                  </div>
                  <div className="symbol-quote-row">
                    <span>Live bid / ask</span>
                    <strong>{item.quote
                      ? `${formatPrice(item.quote.bid, item.meta.digits)} / ${formatPrice(item.quote.ask, item.meta.digits)}`
                      : 'No live quote received'}</strong>
                  </div>
                  <FeedFreshness symbol={item.meta} />
                </Link>
              )
            })}
          </section>
          {state.isPending
            ? <LoadingPanel label={`Loading ${symbol} market context…`} />
            : state.data
              ? <>
                <FeedFreshness symbol={selected} />
                <StorylineCards snapshot={state.data} digits={selected?.digits ?? 5}
                  utcOffset={selected?.utc_offset ?? 0} />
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
              </>
              : <EmptyState title="Market context unavailable" detail="The backend has not returned a snapshot for this symbol." />}
        </div>}
    </>
  )
}

function SymbolPage() {
  const { symbol = '' } = useParams()
  const { symbols, setSymbol } = useDesk()
  const selected = symbols.find((item) => item.symbol === symbol)
  const [timeframe, setTimeframe] = useState('H1')
  useEffect(() => {
    if (selected) setSymbol(selected.symbol)
  }, [selected, setSymbol])

  const state = useQuery({
    queryKey: ['state', symbol],
    queryFn: () => api.state(symbol),
    enabled: Boolean(selected),
    refetchInterval: 60_000,
  })
  const candles = useQuery({
    queryKey: ['candles', symbol, timeframe],
    queryFn: () => api.candles(symbol, timeframe, 1500),
    enabled: Boolean(selected),
    refetchInterval: 60_000,
  })
  const current = useQuery({
    queryKey: ['storylines', symbol],
    queryFn: () => api.currentStorylines(symbol),
    enabled: Boolean(selected),
    refetchInterval: 60_000,
  })
  const history = useQuery({
    queryKey: ['storyline-history', symbol],
    queryFn: () => api.storylineHistory(symbol),
    enabled: Boolean(selected),
  })
  const setups = useQuery({
    queryKey: ['setups', symbol],
    queryFn: () => api.setups(symbol),
    enabled: Boolean(selected),
    refetchInterval: 60_000,
  })
  const quotes = useQuery({ queryKey: ['quotes'], queryFn: api.quotes, refetchInterval: 30_000 })

  if (!selected) {
    return <StatusScreen title="Symbol not found" detail="This market is not present in the authenticated MT5 feed." />
  }

  const activeStorylines = current.data
    ? [current.data.MN1, current.data.W1, current.data.D1].filter(
      (item): item is StorylineLifecycle => item !== null,
    )
    : []
  const daily = current.data?.D1
  const targetText = daily?.target_zone
    ? formatPrice(daily.target_zone.price, selected.digits)
    : 'no target'
  const sentence = daily
    ? `Daily ${daily.direction} since ${formatBrokerEpoch(daily.start_t, selected.utc_offset)}. Target zone ${targetText}. Look for ${daily.direction === 'bullish' ? 'buys' : 'sells'} on H4 rejections with an H1 break.`
    : 'No active daily storyline is available from the stored candle history.'
  const failed = state.isError || candles.isError || current.isError || history.isError || setups.isError || quotes.isError
  const error = state.error ?? candles.error ?? current.error ?? history.error ?? setups.error ?? quotes.error
  const quote = quotes.data?.find((item) => item.symbol === symbol)

  return (
    <>
      <PageHeading title={symbol} subtitle="Candle history, active storylines, target estimates, and prior outcomes."
        refreshing={state.isFetching || candles.isFetching || current.isFetching || setups.isFetching} />
      {failed && error && <ErrorBanner message={messageOf(error)} />}
      <FeedFreshness symbol={selected} />
      <section className="live-quote-panel" aria-label="Most recently received bid and ask">
        <div><span className="eyebrow">LATEST MT5 QUOTE</span>
          <strong>{quote
            ? `${formatPrice(quote.bid, selected.digits)} bid · ${formatPrice(quote.ask, selected.digits)} ask`
            : 'No quote received yet'}</strong></div>
        <small>{quote
          ? `Tick observed ${formatBrokerEpoch(quote.observed_t, quote.utc_offset)} local · received ${formatLocalTime(quote.received_at)} local`
          : 'The EA must be updated and running to provide bid/ask quotes.'}</small>
      </section>
      <section className="symbol-storyline-panel">
        <div className="symbol-storyline-copy">
          <span className="eyebrow">DAILY STORYLINE GUIDE</span>
          <p>{sentence}</p>
          <small>Targets are system estimates. Setup signals are not confirmed fills.</small>
        </div>
        {daily && <div className="storyline-progress">
          <div className="progress-label"><span>Progress toward current target</span>
            <strong>{daily.progress_percent == null ? 'Unavailable' : `${daily.progress_percent}%`}</strong></div>
          <div className="progress-track" role="progressbar" aria-valuemin={0} aria-valuemax={100}
            aria-valuenow={daily.progress_percent ?? 0}>
            <span style={{ width: `${daily.progress_percent ?? 0}%` }} />
          </div>
          <div className="timeline-labels">
            <span>Start · {formatBrokerEpoch(daily.start_t, selected.utc_offset)}</span>
            <span>Now</span>
            <span>{daily.target_zone ? `Target · ${formatPrice(daily.target_zone.price, selected.digits)}` : 'No target'}</span>
          </div>
        </div>}
      </section>

      <section className="storyline-grid symbol-storyline-grid" aria-label="Current monthly, weekly, and daily storylines">
        {(['MN1', 'W1', 'D1'] as const).map((tf) => {
          const item = current.data?.[tf] ?? null
          return <article className="story-card" key={tf}>
            <div className="card-topline"><span>{tf} ACTIVE STORYLINE</span>
              <span className="timeframe-tag">{tf}</span></div>
            {item
              ? <>
                <div className={`story-direction ${directionClass(item.direction)}`}>
                  <span className="direction-dot" />{item.direction}</div>
                <div className="story-level">{formatPrice(item.starting_level, selected.digits)}
                  <small>starting level · {item.days_active} days active</small></div>
                <div className="story-foot">
                  <span>Start · {formatBrokerEpoch(item.start_t, selected.utc_offset)}</span>
                  <span>{item.target_zone ? `Target ${formatPrice(item.target_zone.price, selected.digits)}` : 'No target'}</span>
                </div>
              </>
              : <div className="no-story">No active storyline identified</div>}
          </article>
        })}
      </section>

      <section className="panel chart-panel">
        <div className="panel-heading chart-panel-heading">
          <div><h2>Price structure</h2><p>Stored closed candles with system levels and advisory overlays.</p></div>
          <div className="timeframe-switcher" aria-label="Chart timeframe">
            {(['H1', 'H4', 'D1', 'W1', 'MN1'] as const).map((tf) =>
              <button type="button" key={tf} className={timeframe === tf ? 'selected' : ''}
                aria-pressed={timeframe === tf} onClick={() => setTimeframe(tf)}>{tf}</button>)}
          </div>
        </div>
        {candles.isPending
          ? <LoadingPanel label={`Loading ${timeframe} candle history…`} />
          : candles.data?.length && state.data && current.data
            ? <Suspense fallback={<LoadingPanel label="Loading chart renderer…" />}>
              <CandleChart candles={candles.data} timeframe={timeframe}
                utcOffset={selected.utc_offset} snapshot={state.data} storylines={activeStorylines}
                setups={setups.data ?? []} />
            </Suspense>
            : <EmptyState title="No chart data" detail="The backend has no completed candles for this symbol and timeframe." />}
      </section>

      <section className="panel">
        <PanelHeading title="Past storylines" subtitle="Historical system storyline lifecycles and their recorded outcomes." />
        {history.isPending
          ? <LoadingPanel label="Loading storyline history…" />
          : history.data?.length
            ? <div className="storyline-history-list">{history.data.map((item) => (
              <article className="history-row" key={item.id}>
                <div className={`history-direction ${directionClass(item.direction)}`}>
                  <strong>{item.timeframe} · {item.direction}</strong>
                  <span>{item.outcome}</span>
                </div>
                <div><small>Started</small><strong>{formatBrokerEpoch(item.start_t, selected.utc_offset)}</strong></div>
                <div><small>Ended</small><strong>{formatBrokerEpoch(item.ended_t, selected.utc_offset)}</strong></div>
                <div><small>First target estimate</small><strong>
                  {item.target_history[0]?.price == null ? 'No target' : formatPrice(item.target_history[0].price, selected.digits)}
                </strong></div>
                <div><small>Replacement</small><strong>{item.replaced_by ?? '—'}</strong></div>
              </article>
            ))}</div>
            : <EmptyState title="No storyline history" detail="Past storylines appear after the backend identifies them." />}
      </section>
    </>
  )
}

function formatBrokerEpoch(value: number | null, offset: number): string {
  if (value == null) return '—'
  const utcSeconds = brokerTimeToUtcSeconds(value, offset)
  return formatLocalTime(new Date(utcSeconds * 1000).toISOString())
}

function StorylineCards({ snapshot, digits, utcOffset }: {
  snapshot: Snapshot
  digits: number
  utcOffset: number
}) {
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
              <div className="story-foot"><span>Started · {formatBrokerEpoch(event.since_t, utcOffset)} local</span>
                <span>{event.strength} break</span></div>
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
  if (!symbol || symbol.feed_status === 'unknown') {
    return <div className="warning-banner" role="status">
      Market hours are not configured for this symbol, so stale-feed status is unknown.
    </div>
  }
  const lastReceived = formatLocalTime(symbol.feed_received_at)
  if (symbol.feed_status === 'closed') {
    return <div className="freshness-strip" role="status">
      <strong>Configured market is closed</strong>
      <span>A missing quote during this scheduled closure is not treated as a feed failure.</span>
      {symbol.feed_received_at && <span>Last feed receipt: {lastReceived}, your local time.</span>}
    </div>
  }
  return (
    <div className={symbol.feed_status === 'stale' ? 'warning-banner' : 'freshness-strip'}
      role={symbol.feed_status === 'stale' ? 'alert' : 'status'}>
      <strong>{symbol.feed_status === 'stale' ? 'MT5 feed appears stale during configured market hours' : 'Feed recently received'}</strong>
      <span>{symbol.age_minutes == null
        ? 'No live feed receipt has been recorded for this market session.'
        : `Last feed receipt ${formatAge(symbol.age_minutes)} ago (${lastReceived}, your local time).`}</span>
    </div>
  )
}

function SetupsPage() {
  const { symbols } = useDesk()
  const [symbolFilter, setSymbolFilter] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [gradeFilter, setGradeFilter] = useState('')
  const [fromDate, setFromDate] = useState('')
  const [toDate, setToDate] = useState('')
  const setups = useQuery({
    queryKey: ['setups'],
    queryFn: () => api.setups(),
    refetchInterval: 60_000,
  })
  const grades = [...new Set((setups.data ?? []).map((setup) => setup.grade))].sort()
  const filteredSetups = (setups.data ?? []).filter((setup) => {
    if (symbolFilter && setup.symbol !== symbolFilter) return false
    if (gradeFilter && setup.grade !== gradeFilter) return false
    if (statusFilter === 'closed' && !['tp', 'sl'].includes(setup.status)) return false
    if (statusFilter && statusFilter !== 'closed' && setup.status !== statusFilter) return false
    const createdAt = setup.created_at ? new Date(setup.created_at).getTime() : null
    if (fromDate && (createdAt == null || createdAt < new Date(`${fromDate}T00:00`).getTime())) return false
    if (toDate && (createdAt == null || createdAt >= new Date(`${toDate}T23:59:59.999`).getTime())) return false
    return true
  })
  return (
    <>
      <PageHeading title="Setups" subtitle="System-tracked setup candidates and candle-based outcomes. These are not your MT5 trades."
        refreshing={setups.isFetching} />
      {setups.isError && <ErrorBanner message={messageOf(setups.error)} />}
      <section className="panel">
        <PanelHeading title="System setup board" subtitle="Outcomes are inferred from stored candles, not broker fills." />
        <div className="inline-warning">Entry, stop, target, risk/reward, grades, and expiry are estimates. These are system results—not actual MT5 trades.</div>
        <div className="setup-filters">
          <label>Symbol<select value={symbolFilter} onChange={(event) => setSymbolFilter(event.target.value)}>
            <option value="">All symbols</option>
            {symbols.map((item) => <option key={item.symbol} value={item.symbol}>{item.symbol}</option>)}
          </select></label>
          <label>Status<select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)}>
            <option value="">All statuses</option><option value="armed">Armed</option>
            <option value="touched">Touched</option><option value="expired">Expired</option>
            <option value="closed">Closed (target/stop)</option>
          </select></label>
          <label>Grade<select value={gradeFilter} onChange={(event) => setGradeFilter(event.target.value)}>
            <option value="">All grades</option>{grades.map((grade) => <option key={grade}>{grade}</option>)}
          </select></label>
          <label>Recorded from<input type="date" value={fromDate} onChange={(event) => setFromDate(event.target.value)} /></label>
          <label>Recorded to<input type="date" value={toDate} onChange={(event) => setToDate(event.target.value)} /></label>
        </div>
        {setups.isPending
          ? <LoadingPanel label="Loading setup candidates…" />
          : filteredSetups.length
            ? <div className="setup-grid">{filteredSetups.map((setup) => {
              const metadata = symbols.find((item) => item.symbol === setup.symbol)
              return <SetupCard key={setup.id} setup={setup} digits={metadata?.digits ?? 5}
                utcOffset={metadata?.utc_offset ?? 0} />
            })}</div>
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

function SetupCard({ setup, digits, utcOffset }: { setup: Setup; digits: number; utcOffset: number }) {
  const secondsUntilExpiry = setup.status === 'armed'
    ? expirySecondsRemaining(setup.expiry_t, utcOffset)
    : null
  const expiryMessage = secondsUntilExpiry == null
    ? setup.status === 'touched' ? 'Expiry paused after entry touch' : 'No active expiry countdown'
    : secondsUntilExpiry <= 0
      ? 'Expiry time has passed; waiting for next candle update'
      : `${formatAge(Math.max(1, Math.ceil(secondsUntilExpiry / 60)))} remaining`
  return (
    <article className="setup-card">
      <div className="setup-card-head">
        <span className={`side-pill ${directionClass(setup.side)}`}>{setup.side}</span>
        <strong>{setup.symbol}</strong>
        <span className={`status-pill ${setup.status}`}>{setupStatusLabel(setup.status)}</span>
      </div>
      <dl className="setup-values">
        <div><dt>Entry estimate</dt><dd>{formatPrice(setup.entry, digits)}</dd></div>
        <div><dt>Current advisory stop</dt><dd>{formatPrice(setup.sl, digits)}</dd></div>
        <div><dt>Initial stop estimate</dt><dd>{formatPrice(setup.initial_sl, digits)}</dd></div>
        <div><dt>Target estimate</dt><dd>{formatPrice(setup.tp, digits)}</dd></div>
        <div><dt>Risk/reward estimate</dt><dd>{setup.rr.toFixed(2)}R</dd></div>
        <div><dt>Grade heuristic</dt><dd>{setup.grade}</dd></div>
        <div><dt>Expiry countdown</dt><dd>{expiryMessage}</dd></div>
        <div><dt>System outcome</dt><dd>{setup.status === 'tp' || setup.status === 'sl'
          ? `${setupStatusLabel(setup.status)}${setup.result_r == null ? '' : ` · ${setup.result_r.toFixed(2)}R`}`
          : setupStatusLabel(setup.status)}</dd></div>
      </dl>
      <p className="setup-reason">{setup.detail.setup?.tp_note ?? 'Confirmation rules matched'}.
        Status is tracked from candle prices; no order execution or fill is confirmed.</p>
      <p className="setup-reason">Advisory stop stage {setup.sl_stage}: {setup.sl_stage === 0
        ? 'initial stop; later H1 bars may trigger a system reminder.'
        : setup.sl_stage === 1
          ? 'break-even stop reminder recorded; verify manually.'
          : 'stage-two stop reminder recorded; verify manually.'}</p>
      {setup.detail.checks?.length
        ? <ul className="setup-check-list">{setup.detail.checks.map((reason) => <li key={reason}>{reason}</li>)}</ul>
        : null}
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
            {!compact && <div className="delivery-status-list">
              {alert.deliveries.length
                ? alert.deliveries.map((delivery) => (
                  <span key={delivery.channel}>
                    {delivery.channel}: {delivery.status}
                    {delivery.attempts > 0 ? ` · ${delivery.attempts} attempt${delivery.attempts === 1 ? '' : 's'}` : ''}
                  </span>
                ))
                : <span>No delivery channel was enabled for this alert.</span>}
            </div>}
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
            <div><dt>Broker historical timezone</dt><dd>Not configured</dd></div>
          </dl>
          <p className="settings-note">UTC-backed alert and journal dates are shown in your local time. MT5 chart/storyline times use the latest reported server UTC offset; historical broker DST changes are unavailable, so older dates can be off by an hour.</p>
        </section>
        <section className="panel settings-card">
          <PanelHeading title="Market data freshness" subtitle="MT5 closed-candle feed" />
          <p className="settings-note">Feed warnings are evaluated only during a configured market session. Closed hours and listed holidays suppress stale-feed warnings; an unconfigured schedule is shown as unknown.</p>
        </section>
        <section className="panel settings-card">
          <PanelHeading title="Alert delivery" subtitle="Rule-specific channels" />
          <p className="settings-note">Rule triggers use your selected channels, cooldown, and quiet hours. Email/SMS credentials remain backend-only. Browser push is not configured until a browser subscription is registered.</p>
        </section>
      </div>
      <section className="panel">
        <PanelHeading title="Watched symbols" subtitle="Live list from the authenticated backend API" />
        {symbols.length
          ? <div className="table-wrap"><table>
            <thead><tr><th>Symbol</th><th>Digits</th><th>Pip size</th><th>Market/feed</th><th>Last receipt</th></tr></thead>
            <tbody>{symbols.map((item) => (
              <tr key={item.symbol}>
                <td><strong>{item.symbol}</strong></td>
                <td>{item.digits}</td>
                <td>{formatPrice(item.pip, item.digits)}</td>
                <td>{item.market_status} / {item.feed_status}</td>
                <td>{formatLocalTime(item.feed_received_at)} local time</td>
              </tr>
            ))}</tbody>
          </table></div>
          : <EmptyState title="No symbols registered" detail="Symbols appear after the MT5 feeder sends candle data." />}
      </section>
      <AlertRuleSettings symbols={symbols} />
      <MarketScheduleSettings symbols={symbols} />
    </>
  )
}

function AlertRuleSettings({ symbols }: { symbols: SymbolMeta[] }) {
  const queryClient = useQueryClient()
  const rules = useQuery({ queryKey: ['alert-rules'], queryFn: api.alertRules })
  const create = useMutation({
    mutationFn: api.createAlertRule,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['alert-rules'] }),
  })
  const toggle = useMutation({
    mutationFn: ({ id, enabled }: { id: number; enabled: boolean }) => api.setAlertRuleEnabled(id, enabled),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['alert-rules'] }),
  })
  const remove = useMutation({
    mutationFn: api.deleteAlertRule,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['alert-rules'] }),
  })
  const [formError, setFormError] = useState('')
  const [kind, setKind] = useState<AlertRuleWrite['kind']>('new_storyline')

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const formElement = event.currentTarget
    const form = new FormData(formElement)
    const channels = form.getAll('channels').map(String).filter(
      (value): value is AlertRuleWrite['channels'][number] =>
        value === 'email' || value === 'sms' || value === 'browser_push',
    )
    const thresholdValue = String(form.get('threshold_pips') ?? '')
    const gradeValue = String(form.get('minimum_grade') ?? '')
    const quietStart = String(form.get('quiet_start') ?? '') || null
    const quietEnd = String(form.get('quiet_end') ?? '') || null
    if (!channels.length) {
      setFormError('Choose at least one delivery channel.')
      return
    }
    if ((quietStart === null) !== (quietEnd === null)) {
      setFormError('Set both quiet-hour times, or leave both blank.')
      return
    }
    setFormError('')
    const payload: AlertRuleWrite = {
      symbol: String(form.get('symbol') ?? ''),
      kind,
      enabled: true,
      channels,
      threshold_pips: kind === 'level_distance' || kind === 'target_distance'
        ? Number(thresholdValue)
        : null,
      minimum_grade: kind === 'setup_grade' ? gradeValue : null,
      quiet_start: quietStart,
      quiet_end: quietEnd,
      timezone: String(form.get('timezone') ?? ''),
      cooldown_minutes: Number(form.get('cooldown_minutes') ?? 60),
    }
    create.mutate(payload, {
      onSuccess: () => formElement.reset(),
      onError: (error: unknown) => setFormError(messageOf(error)),
    })
  }

  return (
    <section className="panel">
      <PanelHeading title="Alert rules" subtitle="Create per-symbol rules with delivery channels and quiet hours." />
      {rules.isError && <ErrorBanner message={messageOf(rules.error)} />}
      {formError && <ErrorBanner message={formError} />}
      {create.isError && <ErrorBanner message={messageOf(create.error)} />}
      {toggle.isError && <ErrorBanner message={messageOf(toggle.error)} />}
      {remove.isError && <ErrorBanner message={messageOf(remove.error)} />}
      <form className="alert-rule-form" onSubmit={submit}>
        <label>Symbol<select name="symbol" required disabled={!symbols.length}>
          {symbols.map((item) => <option key={item.symbol} value={item.symbol}>{item.symbol}</option>)}
        </select></label>
        <label>Trigger<select value={kind} onChange={(event) => setKind(event.target.value as AlertRuleWrite['kind'])}>
          <option value="new_storyline">New storyline</option>
          <option value="level_distance">Price near a level</option>
          <option value="target_distance">Price near a target</option>
          <option value="setup_grade">Setup at or above grade</option>
          <option value="aligned">All timeframes aligned</option>
          <option value="killzone_open">Kill zone opening</option>
        </select></label>
        {(kind === 'level_distance' || kind === 'target_distance') && <label>Distance · pips
          <input name="threshold_pips" type="number" min="0.1" step="0.1" required /></label>}
        {kind === 'setup_grade' && <label>Minimum grade<select name="minimum_grade" required>
          <option value="A+">A+</option><option value="A">A</option>
          <option value="B">B</option><option value="C">C</option>
        </select></label>}
        <label>Delivery channels<select name="channels" multiple required defaultValue={['email']}>
          <option value="email">Email</option><option value="sms">SMS</option>
          <option value="browser_push">Browser push</option>
        </select></label>
        <label>Quiet hours start<input name="quiet_start" type="time" /></label>
        <label>Quiet hours end<input name="quiet_end" type="time" /></label>
        <label>Quiet-hours timezone<input name="timezone" required maxLength={64}
          defaultValue={Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'} /></label>
        <label>Cooldown · minutes<input name="cooldown_minutes" type="number" min={1} max={1440}
          defaultValue={60} required /></label>
        <div className="form-actions alert-rule-actions">
          <button className="primary-button" disabled={create.isPending || !symbols.length}>
            {create.isPending ? 'Saving…' : 'Add alert rule'}
          </button>
        </div>
      </form>
      <p className="settings-note">Distance thresholds use the stored symbol pip size. Browser push requires a supported browser and an active subscription. Rules never place or manage orders.</p>
      {rules.isPending
        ? <LoadingPanel label="Loading alert rules…" />
        : rules.data?.length
          ? <div className="alert-rule-list">{rules.data.map((rule) => (
            <article className="alert-rule-row" key={rule.id}>
              <div><strong>{rule.symbol} · {rule.kind.replaceAll('_', ' ')}</strong>
                <small>{rule.channels.join(', ')} · {rule.cooldown_minutes} min cooldown
                  {rule.quiet_start && rule.quiet_end ? ` · quiet ${rule.quiet_start}–${rule.quiet_end} ${rule.timezone}` : ''}
                </small></div>
              <label className="rule-toggle"><input type="checkbox" checked={rule.enabled}
                onChange={(event) => toggle.mutate({ id: rule.id, enabled: event.target.checked })} />Enabled</label>
              <button className="text-button danger-text" onClick={() => remove.mutate(rule.id)}>Remove</button>
            </article>
          ))}</div>
          : <EmptyState title="No alert rules yet" detail="Add a rule above to receive event-driven alerts." />}
    </section>
  )
}

function MarketScheduleSettings({ symbols }: { symbols: SymbolMeta[] }) {
  const queryClient = useQueryClient()
  const schedules = useQuery({ queryKey: ['market-schedules'], queryFn: api.marketSchedules })
  const [selectedSymbol, setSelectedSymbol] = useState('')
  const symbol = symbols.some((item) => item.symbol === selectedSymbol)
    ? selectedSymbol
    : symbols[0]?.symbol ?? ''
  const schedule = schedules.data?.find((item) => item.symbol === symbol)
  const save = useMutation({
    mutationFn: ({ targetSymbol, value }: {
      targetSymbol: string
      value: Omit<MarketSchedule, 'symbol'>
    }) => api.saveMarketSchedule(targetSymbol, value),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['market-schedules'] }),
        queryClient.invalidateQueries({ queryKey: ['symbols'] }),
      ])
    },
  })
  const remove = useMutation({
    mutationFn: (targetSymbol: string) => api.deleteMarketSchedule(targetSymbol),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['market-schedules'] }),
        queryClient.invalidateQueries({ queryKey: ['symbols'] }),
      ])
    },
  })

  return (
    <section className="panel">
      <PanelHeading title="Per-symbol market schedules" subtitle="Use the market's IANA timezone; weekends and listed holiday dates will not trigger stale-feed warnings." />
      {schedules.isError && <ErrorBanner message={messageOf(schedules.error)} />}
      {save.isError && <ErrorBanner message={messageOf(save.error)} />}
      {remove.isError && <ErrorBanner message={messageOf(remove.error)} />}
      {schedules.isPending
        ? <LoadingPanel label="Loading market schedules…" />
        : symbols.length
          ? <div className="schedule-editor">
            <label>Symbol<select value={symbol} onChange={(event) => setSelectedSymbol(event.target.value)}>
              {symbols.map((item) => <option key={item.symbol} value={item.symbol}>{item.symbol}</option>)}
            </select></label>
            <MarketScheduleEditor key={`${symbol}:${Boolean(schedule)}`} symbol={symbol} schedule={schedule}
              saving={save.isPending} removing={remove.isPending}
              onSave={(value) => save.mutate({ targetSymbol: symbol, value })}
              onDelete={() => remove.mutate(symbol)} />
          </div>
          : <EmptyState title="No symbols registered" detail="Market schedules can be configured after the MT5 feed adds symbols." />}
      <p className="settings-note">For overnight sessions, set the opening and closing times in the same timezone. Holiday dates refer to the session's opening date. This schedule affects feed warnings only; it does not control trading logic.</p>
    </section>
  )
}

function MarketScheduleEditor({ symbol, schedule, saving, removing, onSave, onDelete }: {
  symbol: string
  schedule: MarketSchedule | undefined
  saving: boolean
  removing: boolean
  onSave: (value: Omit<MarketSchedule, 'symbol'>) => void
  onDelete: () => void
}) {
  const [timezone, setTimezone] = useState(schedule?.timezone ?? '')
  const [weekdays, setWeekdays] = useState<number[]>(schedule?.weekdays ?? [1, 2, 3, 4, 5])
  const [openTime, setOpenTime] = useState(schedule?.open_time ?? '')
  const [closeTime, setCloseTime] = useState(schedule?.close_time ?? '')
  const [holidayText, setHolidayText] = useState(schedule?.holidays.join('\n') ?? '')
  const [staleMinutes, setStaleMinutes] = useState(schedule?.stale_after_minutes ?? 120)
  const [formError, setFormError] = useState('')

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const holidays = holidayText.split(/\r?\n/).map((item) => item.trim()).filter(Boolean)
    if (weekdays.length === 0 || !timezone || !openTime || !closeTime) {
      setFormError('Choose a timezone, at least one trading day, and both session times.')
      return
    }
    setFormError('')
    onSave({
      timezone, weekdays, open_time: openTime, close_time: closeTime, holidays,
      stale_after_minutes: staleMinutes,
    })
  }

  return (
    <form className="schedule-form" onSubmit={submit}>
      <label>IANA timezone<input required maxLength={64} placeholder="e.g. Europe/London"
        value={timezone} onChange={(event) => setTimezone(event.target.value)} /></label>
      <label>Session opens<input type="time" required value={openTime}
        onChange={(event) => setOpenTime(event.target.value)} /></label>
      <label>Session closes<input type="time" required value={closeTime}
        onChange={(event) => setCloseTime(event.target.value)} /></label>
      <fieldset className="weekday-fields">
        <legend>Trading days · {symbol}</legend>
        {['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map((label, day) => (
          <label key={label}><input type="checkbox" checked={weekdays.includes(day)}
            onChange={(event) => setWeekdays((current) => event.target.checked
              ? [...current, day].sort((a, b) => a - b)
              : current.filter((item) => item !== day))} />{label}</label>
        ))}
      </fieldset>
      {formError && <ErrorBanner message={formError} />}
      <label>Market holidays · YYYY-MM-DD, one per line<textarea rows={3} maxLength={2200}
        value={holidayText} onChange={(event) => setHolidayText(event.target.value)} /></label>
      <label>Stale after · minutes<input type="number" min={5} max={1440} required
        value={staleMinutes} onChange={(event) => setStaleMinutes(Number(event.target.value))} /></label>
      <div className="form-actions schedule-actions">
        <button className="primary-button" disabled={saving || !symbol}>
          {saving ? 'Saving…' : schedule ? 'Update schedule' : 'Save schedule'}
        </button>
        {schedule && <button type="button" className="secondary-button" disabled={removing}
          onClick={onDelete}>{removing ? 'Removing…' : 'Remove schedule'}</button>}
      </div>
    </form>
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
  return <span className="brand-content">
    <span className="brand-logo-frame">
      <img className="brand-logo" src={abyUniversityLogo} alt="" />
    </span>
    <span className="brand-name"><strong>All By Yourself</strong><small>UNIVERSITY</small></span>
  </span>
}

function PageIcon({ name }: { name: PageIconName }) {
  return (
    <svg className="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {name === 'today' && <>
        <rect x="3.5" y="3.5" width="7" height="7" rx="1" />
        <rect x="13.5" y="3.5" width="7" height="7" rx="1" />
        <rect x="3.5" y="13.5" width="7" height="7" rx="1" />
        <rect x="13.5" y="13.5" width="7" height="7" rx="1" />
      </>}
      {name === 'setups' && <>
        <path d="M4 19V5m0 4h3v5H4M11 19V3m0 5h3v7h-3M18 19V7m0 4h3v5h-3" />
      </>}
      {name === 'alerts' && <>
        <circle cx="10.8" cy="10.8" r="6.6" />
        <path d="m16 16 4.3 4.3" />
      </>}
      {name === 'journal' && <>
        <rect x="5" y="4" width="15" height="17" rx="1.5" />
        <path d="M9 4V2.5M16 4V2.5M8.5 9h8M8.5 13h8M8.5 17h5" />
      </>}
      {name === 'settings' && <>
        <path d="M12 3v2m0 14v2m9-9h-2M5 12H3m15.4-6.4L17 7m-10 10-1.4 1.4m12.8 0L17 17M7 7 5.6 5.6" />
        <circle cx="12" cy="12" r="4" />
      </>}
    </svg>
  )
}

export default App
