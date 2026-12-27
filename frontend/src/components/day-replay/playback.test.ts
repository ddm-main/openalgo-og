import { describe, expect, it } from 'vitest'
import type { DayPrices, ReplayEvent, SetupResult, TestTrade } from '@/api/trade-setups'
import {
  accountAt,
  candlesBy,
  clockAt,
  eventsBy,
  eventsOf,
  momentAt,
  opensAt,
  stepsIn,
  stepsToNext,
  type Timeline,
  tradesOf,
} from './playback'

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
    const line: Timeline = { days: [DAY], byDay: false }
    expect(stepsToNext([watching, ended], line, 0)).toBe(1)
    expect(stepsToNext([watching, ended], line, 1)).toBe(11)
    expect(stepsToNext([watching, ended], line, 11)).toBe(375)
  })

  it('plays a swing test a day at a time', () => {
    // Christmas and the weekend are not trading days.
    const line: Timeline = { days: [DAY, '2026-12-28', '2026-12-29'], byDay: true }
    expect(stepsIn(line)).toBe(3)
    expect(momentAt(line, 0)).toBe(OPENS)
    expect(momentAt(line, 1)).toBe(OPENS + 86_400)
    const opened = opensAt('2026-12-28')
    expect(eventsBy([{ ...ended, time: opened }], momentAt(line, 1))).toHaveLength(0)
    expect(eventsBy([{ ...ended, time: opened }], momentAt(line, 2))).toHaveLength(1)
    expect(stepsToNext([watching, { ...ended, time: opened + 300 }], line, 0)).toBe(1)
    expect(stepsToNext([watching, { ...ended, time: opened + 300 }], line, 1)).toBe(2)
    expect(stepsToNext([watching], line, 1)).toBe(3)
  })

  it('tells once which stocks a swing strategy watches', () => {
    const replay = [
      { date: DAY, events: [watching] },
      { date: '2026-12-28', events: [{ ...watching, time: opensAt('2026-12-28') }, ended] },
    ]
    const days = replay.map((day) => day.date)
    const result = { replay } as SetupResult
    expect(eventsOf(result, { days, byDay: true })).toEqual([watching, ended])
    expect(eventsOf(result, { days: [days[1]], byDay: false })).toHaveLength(2)
  })

  it('shows a trade kept for swing on every day it is open', () => {
    const later = opensAt('2026-12-29')
    const kept = { ...sold, exits: [{ time: later, price: 100, quantity: 10, reason: 'stop' }] }
    const on = (day: string) => tradesOf([kept], { days: [day], byDay: false })
    expect(on('2026-12-23')).toHaveLength(0)
    expect(on(DAY)).toHaveLength(1)
    expect(on('2026-12-28')).toHaveLength(1)
    expect(on('2026-12-29')).toHaveLength(1)
    expect(on('2026-12-30')).toHaveLength(0)
  })

  it('values a sold trade with a part already closed', () => {
    const account = accountAt([sold], () => prices, clockAt(DAY, 3))
    // 4 closed 1 rupee lower, 6 still open at 102, 1 rupee higher.
    expect(account.open).toBe(4 - 6)
    expect(account.used).toBe(606)
    expect(account.held[0].quantity).toBe(6)
    expect(account.made).toBe(0)
  })

  it('counts more that was bought only once it was bought', () => {
    const grown: TestTrade = {
      ...sold,
      side: 'buy',
      first_price: 100,
      entry_price: 101,
      quantity: 15,
      more: [{ time: OPENS + 180, price: 103, quantity: 5 }],
      exits: [{ time: OPENS + 600, price: 105, quantity: 15, reason: 'target' }],
    }
    const before = accountAt([grown], () => prices, clockAt(DAY, 3))
    expect(before.held[0]).toMatchObject({ quantity: 10, average: 100, gain: 20 })
    const after = accountAt([grown], () => prices, clockAt(DAY, 4))
    expect(after.held[0]).toMatchObject({ quantity: 15, average: 101, gain: 45 })
    expect(after.used).toBe(1515)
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
