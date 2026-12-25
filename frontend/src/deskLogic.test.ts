import { describe, expect, it } from 'vitest'
import type { Setup } from './api'
import { brokerTimeToUtcSeconds, expirySecondsRemaining, sortByAttention, symbolAttention } from './deskLogic'

function setup(status: string): Setup {
  return {
    id: 1, symbol: 'EURUSD', side: 'buy', entry: 1, sl: 0.9, initial_sl: 0.9, tp: 1.2, rr: 2,
    status, sl_stage: 0, result_price: null, result_r: null, h4_t: 0, expiry_t: 0,
    created_at: null, grade: 'A', detail: {},
  }
}

describe('symbol attention and broker timestamps', () => {
  it('prioritizes touched setups, then armed setups, then wait', () => {
    const items = [
      { symbol: 'A', setups: [] },
      { symbol: 'B', setups: [setup('armed')] },
      { symbol: 'C', setups: [setup('touched')] },
    ]
    expect(symbolAttention(items[0].setups)).toBe('wait')
    expect(sortByAttention(items, (item) => symbolAttention(item.setups)).map((item) => item.symbol))
      .toEqual(['C', 'B', 'A'])
  })

  it('converts broker-wall timestamps and expiry using the reported offset', () => {
    const serverEpoch = 1_700_000_000
    expect(brokerTimeToUtcSeconds(serverEpoch, 7200)).toBe(serverEpoch - 7200)
    expect(expirySecondsRemaining(serverEpoch, 7200, (serverEpoch - 7200 - 10) * 1000)).toBe(10)
  })
})
