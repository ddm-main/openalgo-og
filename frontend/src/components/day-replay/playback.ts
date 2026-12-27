import type { DayPrices, ReplayEvent, SetupResult, TestTrade } from '@/api/trade-setups'

/** Minutes in a trading day, 9:15 to 15:30. */
export const DAY_MINUTES = 375

/** When a day's trading opens, in epoch seconds. */
export const opensAt = (day: string): number => Date.parse(`${day}T09:15:00+05:30`) / 1000

/** The moment reached once `minutes` candles have closed. */
export const clockAt = (day: string, minutes: number): number => opensAt(day) + minutes * 60

/** What had happened by a moment. A minute's events are known once it has closed. */
export const eventsBy = (events: ReplayEvent[], clock: number): ReplayEvent[] =>
  events.filter((event) => event.time < clock)

/** What is played: one day a minute at a time, or a run of days a day at a time. */
export interface Timeline {
  /** The days played, YYYY-MM-DD, oldest first. */
  days: string[]
  byDay: boolean
}

export const stepsIn = ({ days, byDay }: Timeline): number => (byDay ? days.length : DAY_MINUTES)

/** The moment reached once `steps` minutes, or days, have passed. */
export function momentAt({ days, byDay }: Timeline, steps: number): number {
  if (!byDay) return clockAt(days[0], steps)
  return steps === 0 ? opensAt(days[0]) : opensAt(days[steps - 1]) + 86_400
}

/** How many steps to show to reach the next event after the ones shown; all of them if none. */
export function stepsToNext(events: ReplayEvent[], line: Timeline, steps: number): number {
  const clock = momentAt(line, steps)
  const next = events.find((event) => event.time >= clock)
  if (!next) return stepsIn(line)
  if (line.byDay) return line.days.filter((day) => opensAt(day) <= next.time).length
  return Math.min(DAY_MINUTES, Math.floor((next.time - opensAt(line.days[0])) / 60) + 1)
}

/** The events of the days played. A swing strategy watches the same stocks, so that is told once. */
export function eventsOf(result: SetupResult, { days, byDay }: Timeline): ReplayEvent[] {
  const told = (result.replay ?? []).filter((day) => days.includes(day.date))
  return told.flatMap(({ events }, place) =>
    byDay && place > 0 ? events.filter((event) => event.kind !== 'watching') : events
  )
}

/** The trades open at any time in the days played, those kept from an earlier day included. */
export function tradesOf(trades: TestTrade[], { days }: Timeline): TestTrade[] {
  const first = opensAt(days[0])
  const last = opensAt(days[days.length - 1]) + 86_400
  return trades.filter(
    (trade) => trade.entry_time < last && trade.exits[trade.exits.length - 1].time >= first
  )
}

/** How many of a stock's candles had closed by a moment. */
export function candlesBy(prices: DayPrices, clock: number): number {
  const after = prices.time.findIndex((time) => time >= clock)
  return after === -1 ? prices.time.length : after
}

export interface HeldTrade {
  trade: TestTrade
  quantity: number
  /** What it was bought at so far, on average. */
  average: number
  /** Null while the stock's prices are not here. */
  price: number | null
  /** Before charges, parts already closed included; null without a price. */
  gain: number | null
}

export interface Account {
  held: HeldTrade[]
  closed: TestTrade[]
  /** The money in open trades. */
  used: number
  /** What the closed trades made, after charges. */
  made: number
  /** What the open trades would make now, before charges; null when a price is missing. */
  open: number | null
}

/** How much of a trade had been bought by a moment, and at what average price. */
export function boughtBy(trade: TestTrade, clock: number): { quantity: number; average: number } {
  const more = trade.more ?? []
  const later = more.filter((buy) => buy.time >= clock)
  if (later.length === 0) return { quantity: trade.quantity, average: trade.entry_price }
  const first = trade.quantity - more.reduce((sum, buy) => sum + buy.quantity, 0)
  const buys = [
    { price: trade.first_price ?? trade.entry_price, quantity: first },
    ...more.filter((buy) => buy.time < clock),
  ]
  const quantity = buys.reduce((sum, buy) => sum + buy.quantity, 0)
  const cost = buys.reduce((sum, buy) => sum + buy.price * buy.quantity, 0)
  return { quantity, average: cost / quantity }
}

/** The practice account at a moment of the day. */
export function accountAt(
  trades: TestTrade[],
  pricesOf: (symbol: string) => DayPrices | undefined,
  clock: number
): Account {
  const held: HeldTrade[] = []
  const closed: TestTrade[] = []
  for (const trade of trades) {
    if (trade.entry_time >= clock) continue
    const done = trade.exits.filter((exit) => exit.time < clock)
    const { quantity: bought, average } = boughtBy(trade, clock)
    const quantity = bought - done.reduce((sum, exit) => sum + exit.quantity, 0)
    if (quantity === 0) {
      closed.push(trade)
      continue
    }
    const way = trade.side === 'buy' ? 1 : -1
    const prices = pricesOf(trade.symbol)
    const seen = prices ? candlesBy(prices, clock) : 0
    const price = prices && seen > 0 ? prices.close[seen - 1] : null
    const banked = done.reduce((sum, exit) => sum + (exit.price - average) * way * exit.quantity, 0)
    const gain = price === null ? null : banked + (price - average) * way * quantity
    held.push({ trade, quantity, average, price, gain })
  }
  return {
    held,
    closed,
    used: held.reduce((sum, row) => sum + row.average * row.quantity, 0),
    made: closed.reduce((sum, trade) => sum + trade.net, 0),
    open: held.some((row) => row.gain === null)
      ? null
      : held.reduce((sum, row) => sum + (row.gain ?? 0), 0),
  }
}
