// The Stock Trading page: filters, NSE's daily figures and the day's stock list.
//
// Session routes under /stock-trading/api. The server judges every stock and
// checks every setting; the page sends settings and shows what comes back.
// `webClient` turns a refusal into an Error carrying the server's sentence.

import { webClient } from './client'

const BASE = '/stock-trading/api'

/** The day's list for intraday trades, or the one for trades kept for days. */
export type ListKind = 'stock' | 'swing'

/** Both lists' settings; `stateKey(kind)` is one list's. */
export const STOCK_TRADING_KEY = ['stock-trading', 'state'] as const
export const stateKey = (kind: ListKind) => [...STOCK_TRADING_KEY, kind] as const
/** Every stored day of both lists; `dayKey(kind, date)` is one of them. */
export const DAYS_KEY = ['stock-trading', 'days'] as const
export const dayKey = (kind: ListKind, date: string) => [...DAYS_KEY, 'day', kind, date] as const

export type FilterKey =
  | 'price'
  | 'day_change'
  | 'volume'
  | 'market_cap'
  | 'gap'
  | 'year_range'
  | 'traded_value'
  | 'moving_average'
  | 'trend'
  | 'delivery'
  | 'pe'
  | 'fno_only'

export type Direction = 'both' | 'buy' | 'sell'

/** One filter's switch and its numbers, by field name. */
export type FilterValues = { on: boolean } & Record<string, number | boolean>

export interface FilterConfig {
  filters: Record<FilterKey, FilterValues>
  direction: Direction
  scan_time: string
  last_entry_time: string
  recheck_minutes: number
}

export interface FilterRule {
  id: FilterKey
  label: string
  fields: Record<string, { min: number; max: number; whole: boolean }>
}

export interface ListedStock {
  symbol: string
  name: string
  side: 'buy' | 'sell'
  price: number
  change_pct: number
  volume: number
  /** What the volume was compared with; null when the volume filter is off. */
  compared_volume: number | null
  volume_rule: 'by_time' | 'full_day' | 'off'
  market_cap: number | null
  /** How far it moved over the Trend filter's days. Swing lists only. */
  trend_pct?: number | null
  /** How far its price is from the close of a week before; null when that is not known. */
  week_pct?: number | null
}

export interface DayStock extends ListedStock {
  id: number
  joined_at: string
  removed: boolean
  /** When an update took it off because it no longer passed; null when the trader did. */
  removed_at: string | null
  /** Its closing price that day, or null until NSE's file of the day is loaded. */
  day_close: number | null
}

export interface DayList {
  trade_date: string
  /** Null until a scan has completed. */
  scanned_at: string | null
  /** Worked out afterwards from past prices, not made by a scan on the day. */
  made_later: boolean
  checked_at: string | null
  attempted_at: string
  problem: string | null
  checked: number
  not_checked: number
  stocks: DayStock[]
}

export interface StockDay {
  date: string
  trading_day: boolean
  list: DayList | null
  /** The past list being worked out, or why the last one could not be. It may be another day's. */
  making: {
    date: string
    stage: string
    done: number
    total: number
    problem: string | null
  } | null
}

/** A trading day of a month, and how many stocks its list holds; null without a list. */
export interface MarketDay {
  date: string
  listed: number | null
}

export interface StockTradingState {
  config: FilterConfig
  enabled: boolean
  settings_problem: string | null
  filters: FilterRule[]
  nse: {
    ready: boolean
    /** Whether the newest days have delivery percentages, which only the Delivery filter needs. */
    delivery_ready: boolean
    latest: string | null
    expected: string
    days: number
    days_needed: number
    problem: string | null
  }
  today: string
  trading_day: boolean
  /** The last trading day before today. */
  last_trading_day: string
  running: 'load' | 'scan' | 'recheck' | 'swing' | null
  /** The last file of company figures uploaded, or null without one. */
  company_file: { companies: number; uploaded_at: string } | null
}

export interface StockDetails {
  symbol: string
  nse: {
    date: string
    name: string
    close: number
    previous_close: number
    volume: number
    high_52w: number | null
    low_52w: number | null
    market_cap: number
    average_volume: number | null
    average_traded_value: number | null
    delivery_pct: number | null
    events: { date: string; purpose: string }[]
  } | null
  chart: {
    date: string
    averages: { days: number; value: number | null }[]
    rsi: number | null
    supertrend_up: boolean | null
  } | null
  /** Why there is no chart. */
  chart_problem: string | null
  company: { name: string; value: number }[]
}

export interface TrialResult {
  trade_date: string
  checked: number
  stocks: ListedStock[]
}

interface Envelope<T> {
  data: T
}

export const stockTradingApi = {
  state: async (kind: ListKind): Promise<StockTradingState> =>
    (await webClient.get<Envelope<StockTradingState>>(`${BASE}/state`, { params: { kind } })).data
      .data,

  /** The trading days of a month such as 2026-12, up to today. */
  days: async (kind: ListKind, month: string): Promise<MarketDay[]> =>
    (await webClient.get<Envelope<MarketDay[]>>(`${BASE}/days`, { params: { kind, month } })).data
      .data,

  day: async (kind: ListKind, date: string): Promise<StockDay> =>
    (await webClient.get<Envelope<StockDay>>(`${BASE}/days/${date}`, { params: { kind } })).data
      .data,

  /** Work out a past day's list from the saved filters. */
  makeList: async (kind: ListKind, date: string): Promise<void> => {
    await webClient.post(`${BASE}/days/${date}/list`, undefined, { params: { kind } })
  },

  save: async (kind: ListKind, config: FilterConfig, enabled: boolean): Promise<void> => {
    await webClient.put(`${BASE}/settings`, { config, enabled }, { params: { kind } })
  },

  tryFilters: async (kind: ListKind, config: FilterConfig): Promise<TrialResult> =>
    (await webClient.post<Envelope<TrialResult>>(`${BASE}/try`, { config }, { params: { kind } }))
      .data.data,

  loadNse: async (kind: ListKind): Promise<void> => {
    await webClient.post(`${BASE}/load`, undefined, { params: { kind } })
  },

  /** Make today's list again. */
  scan: async (kind: ListKind): Promise<void> => {
    await webClient.post(`${BASE}/scan`, undefined, { params: { kind } })
  },

  setRemoved: async (kind: ListKind, id: number, removed: boolean): Promise<void> => {
    await webClient.patch(`${BASE}/stocks/${id}`, { removed }, { params: { kind } })
  },

  details: async (symbol: string): Promise<StockDetails> =>
    (await webClient.get<Envelope<StockDetails>>(`${BASE}/stocks/${encodeURIComponent(symbol)}`))
      .data.data,

  uploadCompanyFigures: async (text: string): Promise<{ companies: number; with_pe: number }> =>
    (
      await webClient.put<Envelope<{ companies: number; with_pe: number }>>(
        `${BASE}/company-figures`,
        { text }
      )
    ).data.data,
}
