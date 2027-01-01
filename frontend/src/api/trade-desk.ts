// Setups that are running, their trades, and what the trader asks of them.
//
// A request is written down by the server and acted on within a few seconds,
// so the page reads the desk again rather than assuming a trade has closed.

import { webClient } from './client'
import type { DayPrices, LessonGroup, SetupKind, StudiedTrade } from './trade-setups'

const BASE = '/trade-desk/api'

export const DESK_KEY = ['trade-desk'] as const
export const deskKey = (kinds: SetupKind[]) => [...DESK_KEY, 'desk', ...kinds] as const
export const FRESH_KEY = [...DESK_KEY, 'fresh'] as const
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
  /** Whether the note says why it cannot trade now. */
  blocked: boolean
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
  setup_id: number
  /** What its signal came from: the traded stock, or an option's index. */
  signal_symbol: string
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
  /** How good its signal looked, from 0 to 100, or null when that was not known. */
  score: number | null
  /** What the AI check said about it, or empty. */
  ai: string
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
  /** Ask the trader's AI models about each new trade before it is placed. */
  ai_check: boolean
  /** Two AIs must answer, and the more careful answer counts. */
  ai_two: boolean
  /** Send the day's result to the alert channels after the market closes. */
  day_message: boolean
}

export interface StockValues {
  symbol: string
  stop_pct: number | null
  target_pct: number | null
  quantity: number | null
}

/** An order placed by hand. A null value is the strategy's own. */
export interface OrderAsked {
  run_id: number
  symbol: string
  side: 'buy' | 'sell'
  stop_pct: number | null
  target_pct: number | null
  quantity: number | null
}

/** What such an order would be now, or why it would be refused. */
export type OrderPlan =
  | { refused: string }
  | {
      refused: null
      price: number
      quantity: number
      amount: number
      stop: number
      stop_pct: number
      target: number | null
      target_pct: number | null
      /** What the stop loss would lose, before charges. */
      risk: number
    }

/** What the AI check says about an order placed by hand. */
export type OrderOpinion =
  | { state: 'off' | 'asking' | 'none' }
  | { state: 'answered'; answer: 'take' | 'smaller' | 'skip'; reason: string; by: string }

export const orderOpinionKey = (asked: OrderAsked) => ['order-opinion', asked] as const

export const orderPlanKey = (asked: OrderAsked) => ['order-plan', asked] as const

export interface Desk {
  /** Whether the market has closed for the day. */
  over: boolean
  /** When live prices were last read for the open trades, or null before the first time. */
  priced_at: string | null
  setups: { id: number; name: string; kind: SetupKind; hidden: boolean }[]
  runs: DeskRun[]
  open: DeskTrade[]
  closed: DeskTrade[]
  /** Stocks whose order placed by hand is on its way. */
  ordered: string[]
  events: DeskEvent[]
  settings: DeskSettings
  overrides: StockValues[]
}

interface Tally {
  trades: number
  wins: number
  /** After charges. */
  net: number
  charges: number
}

/** What starting fresh would clear, and what the rounds before it made. */
export interface Fresh extends Tally {
  open: number
  stock_money: number
  option_money: number
  /** Newest first. */
  rounds: (Tally & {
    number: number
    started_at: string
    ended_at: string
    strategies: (Tally & { setup_id: number; kind: SetupKind; name: string })[]
  })[]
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

/** One line of an indicator over the chart's candles; null where it is not known yet. */
export interface WatchLine {
  label: string
  /** 'price', or the name of the rule whose numbers it shares a lower pane with. */
  pane: string
  values: (number | null)[]
}

export interface WatchSignal {
  /** The start of its candle, in epoch seconds. */
  time: number
  at: string
  side: 'buy' | 'sell'
  price: number
  why: string
  traded: boolean
  /** What became of it. */
  said: string
}

export interface WatchCondition {
  label: string
  /** Whether it is the rule that starts a trade, not one that confirms it. */
  starts: boolean
  now: string
  buy: { needs: string; met: boolean }
  sell: { needs: string; met: boolean }
}

/** A stock's chart as one strategy sees it. */
export interface Watch {
  symbol: string
  strategy: string
  kind: SetupKind
  minutes: number
  day: string
  /** The day's first candle, in epoch seconds. */
  day_starts: number
  /** The first candle in view when the chart opens; the earlier ones are there to scroll to. */
  view_from: number
  candles: DayPrices
  lines: WatchLine[]
  signals: WatchSignal[]
  trades: DeskTrade[]
  /** The entry rules at the last candle. */
  conditions: WatchCondition[]
  /** The side every entry rule agrees with at the last candle. */
  agrees: 'buy' | 'sell' | null
  /** The side the day's list has the stock for, or empty when it is not listed. */
  listed_for: 'buy' | 'sell' | 'both' | ''
  running: TradeMode[]
  /** What the next candle has to do for a trade, or null when none can open any more. */
  next: {
    /** When it closes; null for daily candles. */
    closes_at: string | null
    may_buy: boolean
    may_sell: boolean
    buy_above: number | null
    sell_below: number | null
  } | null
  first_entry: string
  last_entry: string | null
}

interface Envelope<T> {
  data: T
}

/** Why a strategy's trades went as they did, and what could be tried. */
export interface Study {
  trades: StudiedTrade[]
  lessons: LessonGroup[]
  suggestions: { title: string; because: string }[]
  /** The day's signals that were not traded; null when they cannot be told. */
  untraded:
    | {
        symbol: string
        at: string
        side: 'buy' | 'sell'
        price: number
        why: string
        said: string
      }[]
    | null
}

interface Result {
  trades: number
  wins: number
  /** After charges. */
  net: number
}

/** What the AI check did for one strategy. */
export interface AiResults {
  /** Trades it was asked about, and those made without it. */
  checked: Result
  unchecked: Result
  /** What it refused, and what those of them that could be followed would have made. */
  refused: Result & { count: number }
  /** How many trades were not opened because no AI answered. */
  unanswered: number
  newest: {
    id: number
    at: string
    symbol: string
    action: 'BUY' | 'SELL'
    answer: 'take' | 'smaller' | 'skip' | 'none'
    reason: string
    by: string
    would_have_made: number | null
  }[]
}

/** One thing a day of trading needs, and what to do when it is missing. */
export interface ReadyPart {
  name: 'broker' | 'prices' | 'stocks' | 'ai' | 'strategies'
  label: string
  ok: boolean
  words: string
}

export const tradeDeskApi = {
  /** Whether the AI check helps a strategy. */
  opinions: async (setupId: number, mode: TradeMode): Promise<AiResults> =>
    (await webClient.get<Envelope<AiResults>>(`${BASE}/opinions/${setupId}`, { params: { mode } }))
      .data.data,

  /** Why there is no trading now, or null, and what trading needs. */
  ready: async (kinds: SetupKind[]): Promise<{ closed: string | null; parts: ReadyPart[] }> =>
    (
      await webClient.get<Envelope<{ closed: string | null; parts: ReadyPart[] }>>(
        `${BASE}/ready?kinds=${kinds.join(',')}`
      )
    ).data.data,

  desk: async (kinds: SetupKind[]): Promise<Desk> =>
    (await webClient.get<Envelope<Desk>>(`${BASE}/desk?kinds=${kinds.join(',')}`)).data.data,

  /** A stock's chart as a strategy sees it, today unless a day is given. */
  watch: async (setupId: number, symbol: string, day: string | null): Promise<Watch> =>
    (
      await webClient.get<Envelope<Watch>>(`${BASE}/charts/${setupId}`, {
        params: day === null ? { symbol } : { symbol, day },
      })
    ).data.data,

  /** What a strategy's own trades show, on a day, or on every day when none is given. */
  study: async (setupId: number, mode: TradeMode, day: string | null): Promise<Study> =>
    (
      await webClient.get<Envelope<Study>>(`${BASE}/studies/${setupId}`, {
        params: day === null ? { mode } : { mode, day },
      })
    ).data.data,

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

  planOrder: async (asked: OrderAsked): Promise<OrderPlan> =>
    (await webClient.post<Envelope<OrderPlan>>(`${BASE}/orders/plan`, asked)).data.data,

  orderOpinion: async (asked: OrderAsked): Promise<OrderOpinion> =>
    (await webClient.post<Envelope<OrderOpinion>>(`${BASE}/orders/opinion`, asked)).data.data,

  placeOrder: async (asked: OrderAsked): Promise<void> => {
    await webClient.post(`${BASE}/orders`, asked)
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

  fresh: async (): Promise<Fresh> =>
    (await webClient.get<Envelope<Fresh>>(`${BASE}/fresh`)).data.data,

  startFresh: async (money: { stock_money: number; option_money: number }): Promise<void> => {
    await webClient.post(`${BASE}/fresh`, money)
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
