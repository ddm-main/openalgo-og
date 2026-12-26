// The Stock Trading page: filters, NSE's daily figures and the day's stock list.
//
// Session routes under /stock-trading/api. The server judges every stock and
// checks every setting; the page sends settings and shows what comes back.
// `webClient` turns a refusal into an Error carrying the server's sentence.

import { webClient } from './client'

const BASE = '/stock-trading/api'

export const STOCK_TRADING_KEY = ['stock-trading', 'state'] as const

export type FilterKey =
  | 'price'
  | 'day_change'
  | 'volume'
  | 'market_cap'
  | 'gap'
  | 'year_range'
  | 'traded_value'
  | 'moving_average'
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
}

export interface TodaysStock extends ListedStock {
  id: number
  joined_at: string
  removed: boolean
}

export interface TodaysList {
  trade_date: string
  /** Null until a scan has completed today. */
  scanned_at: string | null
  checked_at: string | null
  attempted_at: string
  problem: string | null
  checked: number
  not_checked: number
  stocks: TodaysStock[]
}

export interface StockTradingState {
  config: FilterConfig
  enabled: boolean
  settings_problem: string | null
  filters: FilterRule[]
  nse: {
    ready: boolean
    latest: string | null
    expected: string
    days: number
    days_needed: number
    problem: string | null
  }
  today: string
  trading_day: boolean
  list: TodaysList | null
  running: 'load' | 'scan' | 'recheck' | null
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
  state: async (): Promise<StockTradingState> =>
    (await webClient.get<Envelope<StockTradingState>>(`${BASE}/state`)).data.data,

  save: async (config: FilterConfig, enabled: boolean): Promise<void> => {
    await webClient.put(`${BASE}/settings`, { config, enabled })
  },

  tryFilters: async (config: FilterConfig): Promise<TrialResult> =>
    (await webClient.post<Envelope<TrialResult>>(`${BASE}/try`, { config })).data.data,

  loadNse: async (): Promise<void> => {
    await webClient.post(`${BASE}/load`)
  },

  scan: async (): Promise<void> => {
    await webClient.post(`${BASE}/scan`)
  },

  setRemoved: async (id: number, removed: boolean): Promise<void> => {
    await webClient.patch(`${BASE}/stocks/${id}`, { removed })
  },
}
