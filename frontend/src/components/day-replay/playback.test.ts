import { describe, expect, it } from 'vitest'
import type { DayPrices, ReplayEvent, TestTrade } from '@/api/trade-setups'
import { accountAt, candlesBy, clockAt, eventsBy, minutesToNext, opensAt } from './playback'

const DAY = '2026-12-24'
const OPENS = opensAt(DAY)

const prices: DayPrices = {
  time: [OPENS, OPENS + 60, OPENS + 180],
  open: [100, 101, 103],
  high: [101, 102, 104],
  low: [99, 100, 102],
  close: [101, 102, 104],
  volume: [1, 1, 1],
}

const sold: TestTrade = {
  symbol: 'AAA',
  side: 'sell',
  entry_time: OPENS + 60,
  entry_price: 101,
  quantity: 10,
  stop: 105,
  target: 95,
  exits: [
    { time: OPENS + 120, price: 100, quantity: 4, reason: 'part' },
    { time: OPENS + 240, price: 105, quantity: 6, reason: 'stop' },
  ],
  gross: -20,
  charges: 5,
  net: -25,
}

const watching: ReplayEvent = { time: OPENS, kind: 'watching', symbols: ['AAA'] }
const ended: ReplayEvent = { time: OPENS + 600, kind: 'ended', reason: 'loss' }

describe('day playback', () => {
  it('opens at 9:15 in India', () => {
    expect(new Date(OPENS * 1000).toISOString()).toBe('2026-12-24T03:45:00.000Z')
  })

  it('shows a minute only once it has closed', () => {
    expect(eventsBy([watching], clockAt(DAY, 0))).toEqual([])
    expect(eventsBy([watching], clockAt(DAY, 1))).toEqual([watching])
    expect(candlesBy(prices, clockAt(DAY, 0))).toBe(0)
    // The stock did not trade in the third minute.
    expect(candlesBy(prices, clockAt(DAY, 3))).toBe(2)
    expect(candlesBy(prices, clockAt(DAY, 4))).toBe(3)
  })

  it('jumps to the next event, then to the close', () => {
    expect(minutesToNext([watching, ended], DAY, 0)).toBe(1)
    expect(minutesToNext([watching, ended], DAY, 1)).toBe(11)
    expect(minutesToNext([watching, ended], DAY, 11)).toBe(375)
  })

  it('values a sold trade with a part already closed', () => {
    const account = accountAt([sold], () => prices, clockAt(DAY, 3))
    // 4 closed 1 rupee lower, 6 still open at 102, 1 rupee higher.
    expect(account.open).toBe(4 - 6)
    expect(account.used).toBe(606)
    expect(account.held[0].quantity).toBe(6)
    expect(account.made).toBe(0)
  })

  it('counts a closed trade after charges, and none before it opened', () => {
    expect(accountAt([sold], () => prices, clockAt(DAY, 1))).toMatchObject({ held: [], closed: [] })
    const account = accountAt([sold], () => prices, clockAt(DAY, 5))
    expect(account).toMatchObject({ held: [], made: -25, used: 0, open: 0 })
  })

  it('never shows a missing price as zero', () => {
    const account = accountAt([sold], () => undefined, clockAt(DAY, 3))
    expect(account.open).toBeNull()
    expect(account.held[0].gain).toBeNull()
  })
})
