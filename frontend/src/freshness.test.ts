import { describe, expect, it } from 'vitest'
import { getFeedFreshness, STALE_AFTER_MS } from './freshness'

describe('getFeedFreshness', () => {
  const now = Date.parse('2026-06-01T12:00:00Z')

  it('reports unknown when no usable server receipt time exists', () => {
    expect(getFeedFreshness(null, now)).toEqual({ status: 'unknown', ageMinutes: null })
    expect(getFeedFreshness('not-a-date', now)).toEqual({ status: 'unknown', ageMinutes: null })
  })

  it('does not flag a recent feed as stale', () => {
    const recent = new Date(now - STALE_AFTER_MS).toISOString()
    expect(getFeedFreshness(recent, now)).toEqual({ status: 'recent', ageMinutes: 120 })
  })

  it('flags old data as only possibly stale because market closures are not configured', () => {
    const old = new Date(now - STALE_AFTER_MS - 60_000).toISOString()
    expect(getFeedFreshness(old, now)).toEqual({ status: 'possible-stale', ageMinutes: 121 })
  })

  it('does not report a future receipt time as stale', () => {
    const future = new Date(now + 60_000).toISOString()
    expect(getFeedFreshness(future, now)).toEqual({ status: 'recent', ageMinutes: 0 })
  })
})
