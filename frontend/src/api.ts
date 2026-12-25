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
}

export interface Storyline {
  direction: 'bullish' | 'bearish'
  since: string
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
  tp: number
  rr: number
  status: string
  sl_stage: number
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

export interface SystemAlert {
  id: number
  kind: string
  symbol: string
  title: string
  body: string
  created_at: string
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
  state: (symbol: string) => request<Snapshot>(`/state/${encodeURIComponent(symbol)}`),
  setups: (symbol: string) => request<Setup[]>(`/setups?symbol=${encodeURIComponent(symbol)}`),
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
