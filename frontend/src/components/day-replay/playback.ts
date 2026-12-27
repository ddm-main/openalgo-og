import type { DayPrices, ReplayEvent, TestTrade } from '@/api/trade-setups'

/** Minutes in a trading day, 9:15 to 15:30. */
export const DAY_MINUTES = 375

/** When a day's trading opens, in epoch seconds. */
export const opensAt = (day: string): number => Date.parse(`${day}T09:15:00+05:30`) / 1000

/** The moment reached once `minutes` candles have closed. */
export const clockAt = (day: string, minutes: number): number => opensAt(day) + minutes * 60

/** What had happened by a moment. A minute's events are known once it has closed. */
export const eventsBy = (events: ReplayEvent[], clock: number): ReplayEvent[] =>
  events.filter((event) => event.time < clock)

/** How many minutes to show to reach the next event after the ones shown; the whole day if none. */
export function minutesToNext(events: ReplayEvent[], day: string, minutes: number): number {
  const clock = clockAt(day, minutes)
  const next = events.find((event) => event.time >= clock)
  if (!next) return DAY_MINUTES
  return Math.min(DAY_MINUTES, Math.floor((next.time - opensAt(day)) / 60) + 1)
}

/** How many of a stock's candles had closed by a moment. */
export function candlesBy(prices: DayPrices, clock: number): number {
  const after = prices.time.findIndex((time) => time >= clock)
  return after === -1 ? prices.time.length : after
}

export interface HeldTrade {
  trade: TestTrade
  quantity: number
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
    const quantity = trade.quantity - done.reduce((sum, exit) => sum + exit.quantity, 0)
    if (quantity === 0) {
      closed.push(trade)
      continue
    }
    const way = trade.side === 'buy' ? 1 : -1
    const prices = pricesOf(trade.symbol)
    const seen = prices ? candlesBy(prices, clock) : 0
    const price = prices && seen > 0 ? prices.close[seen - 1] : null
    const banked = done.reduce(
      (sum, exit) => sum + (exit.price - trade.entry_price) * way * exit.quantity,
      0
    )
    const gain = price === null ? null : banked + (price - trade.entry_price) * way * quantity
    held.push({ trade, quantity, price, gain })
  }
  return {
    held,
    closed,
    used: held.reduce((sum, row) => sum + row.trade.entry_price * row.quantity, 0),
    made: closed.reduce((sum, trade) => sum + trade.net, 0),
    open: held.some((row) => row.gain === null)
      ? null
      : held.reduce((sum, row) => sum + (row.gain ?? 0), 0),
  }
}
