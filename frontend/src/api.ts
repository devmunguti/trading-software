export type UserRole = 'admin' | 'trader'

export interface WebUser {
  id: number
  email: string
  role: UserRole
  is_active: boolean
  created_at: string
}

export interface SymbolMeta {
  symbol: string
  pip: number
  digits: number
  utc_offset: number
  last_live_received_at: string | null
  last_quote_received_at: string | null
  feed_received_at: string | null
  market_status: 'open' | 'closed' | 'unknown'
  feed_status: 'fresh' | 'stale' | 'closed' | 'unknown'
  age_minutes: number | null
}

export interface MarketSchedule {
  symbol: string
  timezone: string
  weekdays: number[]
  open_time: string
  close_time: string
  holidays: string[]
  stale_after_minutes: number
}

export type AlertRuleKind =
  | 'new_storyline' | 'level_distance' | 'target_distance' | 'setup_grade' | 'aligned' | 'killzone_open'

export interface AlertRule {
  id: number
  symbol: string
  kind: AlertRuleKind
  enabled: boolean
  channels: Array<'email' | 'sms' | 'browser_push'>
  threshold_pips: number | null
  minimum_grade: string | null
  quiet_start: string | null
  quiet_end: string | null
  timezone: string
  cooldown_minutes: number
}

export type AlertRuleWrite = Omit<AlertRule, 'id'>

export interface LiveQuote {
  symbol: string
  observed_t: number
  bid: number
  ask: number
  utc_offset: number
  received_at: string
}

export interface Storyline {
  direction: 'bullish' | 'bearish'
  since: string
  since_t: number
  level: number
  strength: string
  candle: string
}

export interface Snapshot {
  symbol: string
  price: number | null
  storylines: Record<'MN1' | 'W1' | 'D1', Storyline | null>
  alignment: string
  guidance: string[]
  levels: Record<string, { resistance: number[]; support: number[] }>
  pd: { high: number; low: number; day: string } | null
  recent_bias: string
  price_direction: string
  last_setup: {
    id: number
    side: string
    entry: number
    sl: number
    tp: number
    status: string
    grade: string
  } | null
}

export interface Setup {
  id: number
  symbol: string
  side: 'buy' | 'sell'
  entry: number
  sl: number
  initial_sl: number | null
  tp: number
  rr: number
  status: string
  sl_stage: number
  result_price: number | null
  result_r: number | null
  h4_t: number
  expiry_t: number
  created_at: string | null
  grade: string
  detail: {
    setup?: {
      tp_note?: string
      tp_pips?: number
      tags?: string[]
      score?: number
      targets?: Array<{ name: string; price: number; pips?: number }>
    }
    checks?: string[]
  }
}

export interface Candle {
  time: number
  open: number
  high: number
  low: number
  close: number
  volume: number
}

export interface StorylineLifecycle {
  id: number
  symbol: string
  timeframe: 'MN1' | 'W1' | 'D1'
  direction: 'bullish' | 'bearish'
  start_t: number
  start_date: string
  days_active: number
  starting_level: number
  start_price: number | null
  current_price: number | null
  target_zone: { price: number; status: 'waiting' } | null
  target_status: 'waiting' | 'none' | 'reached'
  progress_percent: number | null
  would_be_replaced_by: 'bullish' | 'bearish'
  replaced_by: 'bullish' | 'bearish' | null
  ended_t: number | null
  ended_date: string | null
  active: boolean
  outcome: string
  target_history: Array<{
    sequence: number
    price: number | null
    status: 'waiting' | 'none' | 'reached'
    selected_t: number
    reached_t: number | null
  }>
}

export interface SystemAlert {
  id: number
  kind: string
  symbol: string
  title: string
  body: string
  created_at: string
  deliveries: Array<{
    channel: string
    status: string
    attempts: number
    last_error: string | null
    updated_at: string
  }>
}

export interface ImportedTrade {
  trade_key: string
  symbol: string
  side: 'buy' | 'sell'
  status: 'open' | 'closed' | 'unknown'
  opened_at: number | null
  closed_at: number | null
  volume: number
  net_profit: number
  deal_count: number
  assigned_user_id: number | null
  assigned_by: number | null
}

export interface JournalEntry {
  id: number
  owner_id: number
  owner_email: string | null
  symbol: string
  side: 'buy' | 'sell'
  opened_at: string
  closed_at: string | null
  entry_price: number
  stop_loss: number | null
  take_profit: number | null
  exit_price: number | null
  profit: number | null
  notes: string
  created_at: string
}

export interface JournalWrite {
  symbol: string
  side: 'buy' | 'sell'
  opened_at: string
  closed_at: string | null
  entry_price: number
  stop_loss: number | null
  take_profit: number | null
  exit_price: number | null
  profit: number | null
  notes: string
  owner_id?: number
}

export class ApiError extends Error {
  readonly status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

let csrfToken = ''

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  const method = (init.method ?? 'GET').toUpperCase()
  if (init.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  if (method !== 'GET' && method !== 'HEAD' && csrfToken) {
    headers.set('X-CSRF-Token', csrfToken)
  }

  const response = await fetch(`/api/web${path}`, {
    ...init,
    headers,
    credentials: 'same-origin',
  })
  if (!response.ok) {
    const text = await response.text()
    let message = text || `Request failed (${response.status})`
    if (text) {
      try {
        const payload: unknown = JSON.parse(text)
        if (typeof payload === 'object' && payload !== null && 'detail' in payload &&
            typeof payload.detail === 'string') {
          message = payload.detail
        }
      } catch {
        message = text
      }
    }
    throw new ApiError(message, response.status)
  }
  if (response.status === 204) {
    return undefined as T
  }
  return response.json() as Promise<T>
}

export const api = {
  async login(email: string, password: string): Promise<void> {
    await request<{ user: WebUser }>('/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    })
  },
  async session(): Promise<{ user: WebUser | null }> {
    const result = await request<{ user: WebUser | null; csrf_token: string | null }>('/session')
    csrfToken = result.csrf_token ?? ''
    return { user: result.user }
  },
  async logout(): Promise<void> {
    await request<{ ok: boolean }>('/logout', { method: 'POST' })
    csrfToken = ''
  },
  symbols: () => request<SymbolMeta[]>('/symbols'),
  quotes: () => request<LiveQuote[]>('/quotes'),
  marketSchedules: () => request<MarketSchedule[]>('/market-schedules'),
  saveMarketSchedule: (symbol: string, schedule: Omit<MarketSchedule, 'symbol'>) =>
    request<MarketSchedule>(`/market-schedules/${encodeURIComponent(symbol)}`, {
      method: 'PUT',
      body: JSON.stringify(schedule),
    }),
  deleteMarketSchedule: (symbol: string) =>
    request<void>(`/market-schedules/${encodeURIComponent(symbol)}`, { method: 'DELETE' }),
  alertRules: () => request<AlertRule[]>('/alert-rules'),
  createAlertRule: (rule: AlertRuleWrite) =>
    request<AlertRule>('/alert-rules', { method: 'POST', body: JSON.stringify(rule) }),
  setAlertRuleEnabled: (id: number, enabled: boolean) =>
    request<AlertRule>(`/alert-rules/${id}`, { method: 'PATCH', body: JSON.stringify({ enabled }) }),
  deleteAlertRule: (id: number) =>
    request<void>(`/alert-rules/${id}`, { method: 'DELETE' }),
  state: (symbol: string) => request<Snapshot>(`/state/${encodeURIComponent(symbol)}`),
  setups: (symbol?: string) => request<Setup[]>(
    `/setups?limit=500${symbol ? `&symbol=${encodeURIComponent(symbol)}` : ''}`,
  ),
  candles: (symbol: string, timeframe: string, limit = 1000) =>
    request<Candle[]>(`/candles/${encodeURIComponent(symbol)}/${timeframe}?limit=${limit}`),
  currentStorylines: (symbol: string) =>
    request<Record<'MN1' | 'W1' | 'D1', StorylineLifecycle | null> & { price_source: string }>(
      `/storylines/${encodeURIComponent(symbol)}`,
    ),
  storylineHistory: (symbol: string) =>
    request<StorylineLifecycle[]>(`/storylines/${encodeURIComponent(symbol)}/history`),
  alerts: () => request<SystemAlert[]>('/alerts'),
  deals: () => request<ImportedTrade[]>('/deals'),
  assignDeal: (trade_key: string, user_id: number | null) =>
    request<{ trade_key: string; user_id: number | null }>('/deals/assignment', {
      method: 'POST',
      body: JSON.stringify({ trade_key, user_id }),
    }),
  journal: () => request<JournalEntry[]>('/journal'),
  createJournal: (entry: JournalWrite) =>
    request<JournalEntry>('/journal', { method: 'POST', body: JSON.stringify(entry) }),
  deleteJournal: (id: number) =>
    request<void>(`/journal/${id}`, { method: 'DELETE' }),
  users: () => request<WebUser[]>('/users'),
  createUser: (email: string, role: UserRole, password: string) =>
    request<WebUser>('/users', {
      method: 'POST',
      body: JSON.stringify({ email, role, password }),
    }),
  updateUser: (id: number, update: Partial<Pick<WebUser, 'role' | 'is_active'>> & { password?: string }) =>
    request<WebUser>(`/users/${id}`, { method: 'PATCH', body: JSON.stringify(update) }),
  changePassword: (current_password: string, new_password: string) =>
    request<{ ok: boolean }>('/password', {
      method: 'POST',
      body: JSON.stringify({ current_password, new_password }),
    }),
}
