export const STALE_AFTER_MS = 2 * 60 * 60 * 1000

export type FeedFreshness =
  | { status: 'unknown'; ageMinutes: null }
  | { status: 'recent' | 'possible-stale'; ageMinutes: number }

export function getFeedFreshness(lastReceivedAt: string | null | undefined, now = Date.now()): FeedFreshness {
  if (!lastReceivedAt) return { status: 'unknown', ageMinutes: null }
  const timestamp = Date.parse(lastReceivedAt)
  if (!Number.isFinite(timestamp)) return { status: 'unknown', ageMinutes: null }

  const ageMs = Math.max(0, now - timestamp)
  return {
    status: ageMs > STALE_AFTER_MS ? 'possible-stale' : 'recent',
    ageMinutes: Math.floor(ageMs / 60_000),
  }
}
