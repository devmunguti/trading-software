import type { Setup } from './api'

export type AttentionStatus = 'setup touched' | 'setup armed' | 'wait'

const ATTENTION_ORDER: Record<AttentionStatus, number> = {
  'setup touched': 0,
  'setup armed': 1,
  wait: 2,
}

export function symbolAttention(setups: Setup[]): AttentionStatus {
  if (setups.some((setup) => setup.status === 'touched')) return 'setup touched'
  if (setups.some((setup) => setup.status === 'armed')) return 'setup armed'
  return 'wait'
}

export function sortByAttention<T>(items: T[], getStatus: (item: T) => AttentionStatus): T[] {
  return [...items].sort((left, right) =>
    ATTENTION_ORDER[getStatus(left)] - ATTENTION_ORDER[getStatus(right)],
  )
}

export function brokerTimeToUtcSeconds(serverEpoch: number, serverUtcOffset: number): number {
  return serverEpoch - serverUtcOffset
}

export function expirySecondsRemaining(
  serverExpiryEpoch: number,
  serverUtcOffset: number,
  nowMilliseconds = Date.now(),
): number {
  return serverExpiryEpoch - serverUtcOffset - nowMilliseconds / 1000
}
