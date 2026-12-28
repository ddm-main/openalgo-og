// Saved trade setups and past tests of them.
//
// The server describes every setting (label, limits, choices), so the form is
// drawn from what it sends; the page checks only a number's limits itself. `webClient` turns a
// refusal into an Error carrying the server's sentence.

import { webClient } from './client'

const BASE = '/trade-setups/api'

export type SetupKind = 'stock' | 'swing' | 'option'

/** Each kind has setups and settings of its own; `setupsKey(kind)` is one kind's. */
export const SETUPS_KEY = ['trade-setups', 'setups'] as const
export const setupsKey = (kind: SetupKind) => [...SETUPS_KEY, kind] as const
export const TESTS_KEY = ['trade-setups', 'tests'] as const
export const RECORDS_KEY = ['trade-setups', 'records'] as const
export const versionsKey = (id: number) => [...RECORDS_KEY, 'versions', id] as const
export const TODAY_KEY = ['trade-setups', 'today'] as const
export const indexesKey = (date: string) => ['trade-setups', 'indexes', date] as const
/** What past tests traded on a day; it changes when a test ends. */
export const TESTED_DAY_KEY = [...TESTS_KEY, 'day'] as const

/** A number is null while its field is empty; the page marks it and does not send it. */
export type SettingValue = number | string | boolean | null
export type Values = Record<string, SettingValue>

export interface Setting {
  id: string
  label: string
  kind: 'number' | 'choice' | 'switch' | 'time' | 'symbols' | 'dates'
  default: SettingValue
  min: number
  max: number
  whole: boolean
  unit: string
  choices: { value: string; label: string }[]
  /** Shown only while another setting beside it holds one of these values. */
  when: { field: string; values: SettingValue[] } | null
}

export interface SettingGroup {
  id: string
  label: string
  detail: string
  fields: Setting[]
}

export interface RuleInfo {
  id: string
  label: string
  detail: string
  /** False when the rule has no direction, so it can only confirm a trade. */
  trigger: boolean
  fields: Setting[]
}

export interface SetupSettings {
  entry: Setting[]
  rules: RuleInfo[]
  exits: SettingGroup[]
  partial: Setting[]
  limits: SettingGroup[]
  quantity: Setting[]
  times: Setting[]
  /** Which option to buy, for option setups only. */
  option: Setting[] | null
  most_confirmations: number
  most_partial_exits: number
}

export interface RuleUse {
  rule: string
  values: Values
}

export interface Confirmation extends RuleUse {
  candle: string
}

export interface PartialExit {
  on: boolean
  parts: Values[]
  stop_to_entry: boolean
}

export interface SetupConfig {
  entry: { trigger: RuleUse; confirmations: Confirmation[] } & Record<string, unknown>
  exits: { opposite: RuleUse & { on: boolean }; partial: PartialExit } & Record<string, unknown>
  limits: Record<string, unknown>
  quantity: Values
  times: Values
  option?: Values
}

export interface SavedSetup {
  id: number
  name: string
  config: SetupConfig
  updated_at: string
  /** Left out of the lists until it is asked for. */
  hidden: boolean
}

export interface Totals {
  trades: number
  net: number
  gross: number
  charges: number
  wins: number
  win_rate: number | null
  average_win: number | null
  average_loss: number | null
  profit_factor: number | null
  largest_fall: number
  losing_row: number
}

export interface TestTrade {
  symbol: string
  side: 'buy' | 'sell'
  /** Epoch seconds. */
  entry_time: number
  /** The average, once more was bought. */
  entry_price: number
  /** The first buy's own price, and each one after it. Missing in older tests. */
  first_price?: number
  more?: { time: number; price: number; quantity: number }[]
  /** Missing in tests run before reasons were kept. */
  why?: string
  /** Which setup traded it, in the figures of all setups together. */
  setup?: string
  quantity: number
  stop: number
  target: number | null
  exits: { time: number; price: number; quantity: number; reason: string }[]
  gross: number
  charges: number
  net: number
  /** What an option trade's stop loss and target are prices of: the option, or its index. */
  judged_on?: string
  /** An intraday trade bought again for delivery, to be held for days. */
  kept?: boolean
}

interface Brief {
  trades: number
  wins: number
  net: number
}

export interface SetupResult {
  name: string
  all: Totals
  earlier: Totals | null
  latest: Totals | null
  latest_from: string | null
  days: ({ date: string; ended: string | null } & Brief)[]
  stocks: ({ symbol: string } & Brief)[]
  exits: ({ reason: string } & Brief)[]
  sides: ({ side: 'buy' | 'sell' } & Brief)[]
  /** By the hour trades opened in, 9 for 09:15 to 09:59. */
  hours: ({ hour: number } & Brief)[]
  missed: { reason: string; count: number }[]
  trades: TestTrade[]
  /** Each day's events, in a replay. */
  replay?: { date: string; events: ReplayEvent[] }[]
}

/** One setup with one entry rule in place of its own. */
export interface ComparedRule {
  rule: string
  name: string
  /** The rule the setup already has. */
  own: boolean
  config: SetupConfig
  /** Why not to use it: few, loses, latest_loses or lucky. Empty when it passed every check. */
  doubts: string[]
  /** Its profit without its two best trades. */
  without_best: number
  all: Totals
  earlier: Totals | null
  latest: Totals | null
  latest_from: string | null
}

/** A trade with how far it went and what it shows. */
export interface StudiedTrade extends TestTrade {
  /** The furthest the price went for the trade, and against it, in percent of the entry price. */
  best_pct: number
  worst_pct: number
  lesson: string
  /** The index an option trade followed. */
  index?: string
}

/** How many trades taught one lesson, and what they made. */
export interface LessonGroup {
  lesson: string
  trades: number
  net: number
}

/** The setup with a change made to it, beside the setup as it is. */
export interface TriedChange extends ComparedRule {
  /** What in its trades speaks for the change. */
  because: string
  /** Whether it made more than the setup as it is, in the earlier days and in the latest. */
  better: boolean
}

export interface Improved {
  own: TriedChange
  lessons: LessonGroup[]
  tried: TriedChange[]
  untried: { name: string; problem: string }[]
}

export interface TestResult {
  from: string
  to: string
  days: number
  listed?: number[]
  stocks: number
  setups: SetupResult[]
  /** One setup with every entry rule, best first. Only in a test that asked for it. */
  compared?: { rules: ComparedRule[]; untried: { name: string; problem: string }[] }
  /** The changes tried on one setup. Only in a test that looked for improvements. */
  improved?: Improved
  /** The money and limits the trades shared. Missing in older tests. */
  account?: { money: number; most_open: number; loss: number | null }
  /** All setups at once, sharing the section's money and limits; null with one setup. */
  together?: Omit<SetupResult, 'name'> | null
  /** How the prices compared with NSE's file. Missing in tests run before they were compared. */
  checks?: {
    checked: number
    unchecked: number
    volume_off: number
    left_out: {
      symbol: string
      date: string
      what: string
      broker: number | null
      nse: number | null
    }[]
    left_out_count: number
    /** Stocks your broker gave no prices for, the first 100 by name, and how many in all. */
    no_prices?: string[]
    no_prices_count?: number
    /** Stock days brought to NSE's price after a split or bonus. */
    rescaled?: number
    /** Whole days an option test could not trade: `expired` or `no_file`. */
    days_left_out?: { date: string; why: string }[]
    rough: number
  }
  cautions?: string[]
}

/** One example trade of a setup, in rupees. Every figure is the server's. */
export interface SetupCost {
  /** Why there would be no trade at this price. */
  refused: string | null
  quantity: number
  value: number
  at_risk: number
  /** The loss the setup asks for, when its quantity comes from it. */
  risk_set: number | null
  /** The most money in one stock made the trade smaller than the risk set. */
  held_back: boolean
  charges: number
  target: number | null
  /** Charges as a percentage of the target, or of the loss without one. */
  charges_pct: number
  large: boolean
  /** Used for a stop loss that is only known on the day. */
  assumed_stop_pct: number | null
}

/** A strategy's figures in a list, without its trades. */
export interface BriefTotals extends Brief {
  name: string
  win_rate: number | null
  charges: number
  profit_factor: number | null
  largest_fall: number
}

export interface TestSummary {
  from: string
  to: string
  days: number
  stocks: number
  setups: BriefTotals[]
  /** All of them at once, as they would run; null when every entry rule was tried. */
  all: BriefTotals | null
  by_day: ({ date: string; ended: string | null } & Brief)[]
}

/** What a strategy's own trades made in Sandbox or in Live. */
export interface TradedRecord extends Brief {
  charges: number
  days: number
}

export interface SetupRecord {
  /** Its newest past test; `changed` when its settings were changed since. */
  test:
    | (BriefTotals & { id: number; from: string; to: string; days: number; changed: boolean })
    | null
  sandbox: TradedRecord | null
  live: TradedRecord | null
  /** What the trades closed today made. */
  today: { sandbox: TradedRecord | null; live: TradedRecord | null }
  /** The modes it is running in now. */
  running?: ('sandbox' | 'live')[]
}

/** A strategy's settings from when they were saved until the next version. */
export interface SetupVersion {
  id: number
  saved_at: string
  config: SetupConfig
  /** The newest past test of exactly these settings. */
  test: (BriefTotals & { id: number; from: string; to: string; days: number }) | null
  sandbox: Brief | null
  live: Brief | null
}

/** One strategy's trades on a day, from the newest past test of it that covers the day. */
export interface TestedDay {
  test_id: number
  setup: string
  trades: TestTrade[]
}

/** An index on a day. A figure is null when your broker did not give it. */
export interface IndexMove {
  index: string
  /** Its last price, for today. */
  close: number | null
  previous_close: number | null
  high: number | null
  low: number | null
}

export interface PastTest {
  id: number
  request: {
    setups: { name: string; config: SetupConfig }[]
    days: number
    symbols: string[]
    worse_pct: number
    replay?: boolean
    compare?: boolean
    improve?: boolean
    kind?: SetupKind
    last_day?: string | null
  }
  status: 'running' | 'done' | 'failed' | 'stopped'
  stage: string
  done: number
  total: number
  problem: string | null
  started_at: string
  finished_at: string | null
  /** Its results in short, in the list of tests; null unless it is done. */
  summary?: TestSummary | null
}

export interface PastTestWithResult extends PastTest {
  result: TestResult | null
}

export interface TestList {
  tests: PastTest[]
  most_days: number
  most_swing_days: number
  most_setups: number
  most_symbols: number
  most_replay_days: number
  most_replay_swing_days: number
  fewest_compared_days: number
}

export interface TestRequest {
  setup_ids: number[]
  days: number
  symbols: string[]
  worse_pct: number
  /** Keep each day minute by minute, to play it back. */
  replay?: boolean
  /** Try the one setup with every entry rule. */
  compare?: boolean
  /** Try the changes the one setup's own trades speak for. */
  improve?: boolean
  /** The last day to test, YYYY-MM-DD; null for the last one that is over. */
  last_day?: string | null
}

/** One day's 1-minute candles, or a swing test's daily ones, a column for each figure. */
export interface DayPrices {
  /** Epoch seconds of each candle's start. */
  time: number[]
  open: number[]
  high: number[]
  low: number[]
  close: number[]
  volume: number[]
}

/** Something that happened in a replayed day. `time` is the minute's start. */
export type ReplayEvent = { time: number; setup?: string } & (
  | { kind: 'watching'; symbols: string[] }
  | {
      kind: 'opened'
      symbol: string
      side: 'buy' | 'sell'
      price: number
      quantity: number
      why: string
    }
  | {
      kind: 'more'
      symbol: string
      side: 'buy' | 'sell'
      price: number
      quantity: number
    }
  | {
      kind: 'part' | 'closed'
      symbol: string
      side: 'buy' | 'sell'
      price: number
      quantity: number
      reason: string
      net: number | null
    }
  | {
      kind: 'skipped'
      symbol: string
      side: 'buy' | 'sell'
      price: number
      reason: string
      why: string
    }
  | { kind: 'ended'; reason: string }
)

interface Envelope<T> {
  data: T
}

export const tradeSetupsApi = {
  setups: async (kind: SetupKind): Promise<{ setups: SavedSetup[]; settings: SetupSettings }> =>
    (
      await webClient.get<Envelope<{ setups: SavedSetup[]; settings: SetupSettings }>>(
        `${BASE}/setups?kind=${kind}`
      )
    ).data.data,

  /** What each strategy has made, by its id. */
  records: async (kind: SetupKind): Promise<Record<string, SetupRecord>> =>
    (
      await webClient.get<Envelope<Record<string, SetupRecord>>>(`${BASE}/records`, {
        params: { kind },
      })
    ).data.data,

  today: async (): Promise<{ today: string; trading_day: boolean; last_trading_day: string }> =>
    (
      await webClient.get<
        Envelope<{ today: string; trading_day: boolean; last_trading_day: string }>
      >(`${BASE}/today`)
    ).data.data,

  /** The indexes the option strategies follow, on a day. */
  indexes: async (date: string): Promise<{ indexes: IndexMove[]; problem: string | null }> =>
    (
      await webClient.get<Envelope<{ indexes: IndexMove[]; problem: string | null }>>(
        `${BASE}/indexes/${date}`
      )
    ).data.data,

  testedDay: async (kind: SetupKind, date: string): Promise<TestedDay[]> =>
    (await webClient.get<Envelope<TestedDay[]>>(`${BASE}/days/${date}`, { params: { kind } })).data
      .data,

  add: async (kind: SetupKind, name: string, config: SetupConfig): Promise<number> =>
    (await webClient.post<Envelope<{ id: number }>>(`${BASE}/setups`, { kind, name, config })).data
      .data.id,

  change: async (id: number, name: string, config: SetupConfig): Promise<void> => {
    await webClient.put(`${BASE}/setups/${id}`, { name, config })
  },

  /** Leave it out of the lists, or show it in them again. */
  hide: async (id: number, hidden: boolean): Promise<void> => {
    await webClient.patch(`${BASE}/setups/${id}`, { hidden })
  },

  /** Its settings each time they were changed, the newest first. */
  versions: async (id: number): Promise<SetupVersion[]> =>
    (await webClient.get<Envelope<SetupVersion[]>>(`${BASE}/setups/${id}/versions`)).data.data,

  cost: async (
    kind: SetupKind,
    config: SetupConfig,
    price: number,
    lot: number
  ): Promise<SetupCost> =>
    (await webClient.post<Envelope<SetupCost>>(`${BASE}/costs`, { kind, config, price, lot })).data
      .data,

  remove: async (id: number): Promise<void> => {
    await webClient.delete(`${BASE}/setups/${id}`)
  },

  tests: async (): Promise<TestList> =>
    (await webClient.get<Envelope<TestList>>(`${BASE}/tests`)).data.data,

  test: async (id: number): Promise<PastTestWithResult> =>
    (await webClient.get<Envelope<PastTestWithResult>>(`${BASE}/tests/${id}`)).data.data,

  /** A stock's minutes on one day of a test, as the test saved them. */
  dayPrices: async (id: number, day: string, symbol: string): Promise<DayPrices> =>
    (
      await webClient.get<Envelope<DayPrices>>(`${BASE}/tests/${id}/prices`, {
        params: { day, symbol },
      })
    ).data.data,

  startTest: async (request: TestRequest): Promise<number> =>
    (await webClient.post<Envelope<{ id: number }>>(`${BASE}/tests`, request)).data.data.id,

  stopTest: async (id: number): Promise<void> => {
    await webClient.post(`${BASE}/tests/${id}/stop`)
  },

  /** Plays one day of a finished test back, and answers with the replay's id. */
  playDay: async (id: number, day: string): Promise<number> => {
    const response = await webClient.post<{ data: { id: number } }>(`${BASE}/tests/${id}/play`, {
      day,
    })
    return response.data.data.id
  },

  removeTest: async (id: number): Promise<void> => {
    await webClient.delete(`${BASE}/tests/${id}`)
  },
}
