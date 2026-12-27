// Setups that are running, their trades, and what the trader asks of them.
//
// A request is written down by the server and acted on within a few seconds,
// so the page reads the desk again rather than assuming a trade has closed.

import { webClient } from './client'
import type { SetupKind } from './trade-setups'

const BASE = '/trade-desk/api'

export const DESK_KEY = ['trade-desk'] as const
export const deskKey = (kinds: SetupKind[]) => [...DESK_KEY, 'desk', ...kinds] as const
export const REVIEW_KEY = [...DESK_KEY, 'review'] as const

export type TradeMode = 'sandbox' | 'live'

export interface DeskRun {
  id: number
  kind: SetupKind
  setup_id: number
  name: string
  mode: TradeMode
  status: string
  note: string
  started_at: string
  /** Today's money after charges, open trades included. */
  money: number
  trades: number
  stops: number
  /** Why no more trades open today, or null. */
  ended: string | null
}

export interface DeskTrade {
  id: number
  run_id: number
  /** The strategy that took it. */
  setup: string
  mode: TradeMode
  symbol: string
  exchange: string
  action: 'BUY' | 'SELL'
  /** What the stop loss and target are read on: the traded symbol, or its index. */
  judged_on: string
  status: string
  quantity: number
  held: number
  entry_price: number | null
  last_price: number | null
  /** The average price it was let go at, or null while any of it is held. */
  exit_price: number | null
  /** The entry price times the quantity, once it has filled. */
  amount: number | null
  /** What the first stop loss would lose, or null when it is an index level. */
  risked: number | null
  /** Why the trade was opened, or empty. */
  why: string
  /** How many times more was bought. */
  added: number
  /** An intraday trade bought again for delivery, to be held for days. */
  kept: boolean
  stop: number | null
  target: number | null
  money: number
  charges: number
  exit_reason: string | null
  note: string
  closing: boolean
  opened_at: string | null
  closed_at: string | null
}

/** What the trades closed on one day made in one mode. */
export interface DeskDay {
  date: string
  mode: TradeMode
  trades: number
  wins: number
  net: number
}

export interface DeskEvent {
  id: number
  at: string
  tone: string
  text: string
}

export interface DeskSettings {
  total_on: boolean
  total_loss: number
  review_on: boolean
  review_exit: boolean
  /** Whether the open trades of every setup close too once together they lose the limit. */
  total_close: boolean
  /** Whether stock setups, and option setups, may start with real money. */
  live_stock: boolean
  live_option: boolean
  /** Days a setup must trade in Sandbox before Live, and whether they must end in profit. */
  live_days: number
  live_profit: boolean
  /** What stock setups may use together, in Sandbox and in Live each. */
  stock_money: number
  stock_open: number
  option_money: number
  option_open: number
  /** Keep option prices each evening, because brokers drop them at expiry. */
  save_options: boolean
  /** Build candles from live prices, so every stock is read as its candle closes. */
  live_candles: boolean
  /** Leave out stocks already held for delivery in the account a setup trades in. */
  skip_held: boolean
  /** Send the day's result to the alert channels after the market closes. */
  day_message: boolean
}

export interface StockValues {
  symbol: string
  stop_pct: number | null
  target_pct: number | null
  quantity: number | null
}

export interface Desk {
  setups: { id: number; name: string; kind: SetupKind }[]
  runs: DeskRun[]
  open: DeskTrade[]
  closed: DeskTrade[]
  events: DeskEvent[]
  settings: DeskSettings
  overrides: StockValues[]
}

export interface ReadyCheck {
  label: string
  ok: boolean
  words: string
  /** False when the setup may start without it. */
  needed: boolean
}

export interface ReviewRow {
  mode: TradeMode
  symbol: string
  exchange: string
  product: string
  quantity: number
  average: number | null
  price: number | null
  advice: 'exit' | 'keep' | 'unknown'
  reason: string
  trade_id: number | null
}

export interface Review {
  at: string
  rows: ReviewRow[]
  /** Modes whose positions could not be read. */
  unread: TradeMode[]
}

interface Envelope<T> {
  data: T
}

export const tradeDeskApi = {
  desk: async (kinds: SetupKind[]): Promise<Desk> =>
    (await webClient.get<Envelope<Desk>>(`${BASE}/desk?kinds=${kinds.join(',')}`)).data.data,

  /** What each day of a month such as 2026-12 made. */
  days: async (kinds: SetupKind[], month: string): Promise<DeskDay[]> =>
    (
      await webClient.get<Envelope<DeskDay[]>>(`${BASE}/days`, {
        params: { kinds: kinds.join(','), month },
      })
    ).data.data,

  /** Every trade that opened or closed on a day. */
  day: async (kinds: SetupKind[], date: string): Promise<DeskTrade[]> =>
    (
      await webClient.get<Envelope<DeskTrade[]>>(`${BASE}/days/${date}`, {
        params: { kinds: kinds.join(',') },
      })
    ).data.data,

  check: async (
    setup_id: number,
    mode: TradeMode
  ): Promise<{ ready: boolean; checks: ReadyCheck[] }> =>
    (
      await webClient.post<Envelope<{ ready: boolean; checks: ReadyCheck[] }>>(`${BASE}/checks`, {
        setup_id,
        mode,
      })
    ).data.data,

  start: async (setup_id: number, mode: TradeMode): Promise<void> => {
    await webClient.post(`${BASE}/runs`, { setup_id, mode })
  },

  stop: async (runId: number): Promise<void> => {
    await webClient.post(`${BASE}/runs/${runId}/stop`)
  },

  close: async (tradeId: number): Promise<void> => {
    await webClient.post(`${BASE}/trades/${tradeId}/close`)
  },

  levels: async (tradeId: number, stop: number | null, target: number | null): Promise<void> => {
    await webClient.post(`${BASE}/trades/${tradeId}/levels`, { stop, target })
  },

  answer: async (tradeId: number, held: boolean): Promise<void> => {
    await webClient.post(`${BASE}/trades/${tradeId}/answer`, { held })
  },

  saveSettings: async (settings: DeskSettings): Promise<void> => {
    await webClient.put(`${BASE}/settings`, settings)
  },

  saveStock: async (values: StockValues): Promise<void> => {
    await webClient.put(`${BASE}/overrides`, values)
  },

  review: async (): Promise<Review | null> =>
    (await webClient.get<Envelope<Review | null>>(`${BASE}/review`)).data.data,

  startReview: async (): Promise<void> => {
    await webClient.post(`${BASE}/review`)
  },
}
