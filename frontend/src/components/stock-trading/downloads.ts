import type { DayList } from '@/api/stock-trading'
import type { DeskTrade } from '@/api/trade-desk'
import type { TestTrade } from '@/api/trade-setups'
import { EXITS } from '@/components/trade-desk/words'
import { type CsvCell, saveCsv } from '@/lib/saveCsv'
import type { Counted } from './useDayTrades'

const CRORE = 10_000_000
const moment = new Intl.DateTimeFormat('sv-SE', {
  dateStyle: 'short',
  timeStyle: 'short',
  timeZone: 'Asia/Kolkata',
})

/** A time as Excel reads it, in IST: 2026-12-24 09:30. */
const stamp = (at: string | number | null | undefined): string =>
  at === null || at === undefined || at === ''
    ? ''
    : moment.format(new Date(typeof at === 'number' ? at * 1000 : at))

const TRADE_HEADERS = [
  'Strategy',
  'Mode',
  'Symbol',
  'Side',
  'Quantity',
  'Entry time',
  'Entry price',
  'Exit time',
  'Exit price',
  'Closed by',
  'Stop loss',
  'Target',
  'Charges',
  'Profit after charges',
  'Opened because',
]

/** A past test's trades. One closed in parts has a line for each part's price and reason. */
function testRow(trade: TestTrade, setup: string): CsvCell[] {
  const last = trade.exits.at(-1)
  const sold = trade.exits.reduce((sum, exit) => sum + exit.quantity, 0)
  const paid = trade.exits.reduce((sum, exit) => sum + exit.price * exit.quantity, 0)
  return [
    trade.setup ?? setup,
    'Past test',
    trade.symbol,
    trade.side === 'buy' ? 'Buy' : 'Sell',
    trade.quantity,
    stamp(trade.entry_time),
    trade.entry_price,
    stamp(last?.time),
    sold > 0 ? Number((paid / sold).toFixed(2)) : null,
    trade.exits.map((exit) => EXITS[exit.reason] ?? exit.reason).join(', '),
    trade.stop,
    trade.target,
    trade.charges,
    trade.net,
    trade.why,
  ]
}

function deskRow(trade: DeskTrade): CsvCell[] {
  return [
    trade.setup,
    trade.mode === 'live' ? 'Live' : 'Sandbox',
    trade.symbol,
    trade.action === 'BUY' ? 'Buy' : 'Sell',
    trade.quantity,
    stamp(trade.opened_at),
    trade.entry_price,
    stamp(trade.closed_at),
    trade.exit_price,
    trade.closed_at ? (EXITS[trade.exit_reason ?? ''] ?? trade.exit_reason) : 'Still open',
    trade.stop,
    trade.target,
    trade.charges,
    trade.money,
    trade.why,
  ]
}

export const saveTestTrades = (name: string, trades: TestTrade[], setup = ''): void =>
  saveCsv(
    name,
    TRADE_HEADERS,
    trades.map((trade) => testRow(trade, setup))
  )

export const saveDeskTrades = (name: string, trades: DeskTrade[]): void =>
  saveCsv(name, TRADE_HEADERS, trades.map(deskRow))

/** A day's list, with what trading each stock made. */
export function saveStocks(name: string, list: DayList, trades: Counted[]): void {
  const swing = list.stocks.some((stock) => typeof stock.trend_pct === 'number')
  saveCsv(
    name,
    [
      'Symbol',
      'Name',
      'For',
      'Listed at',
      'Price',
      ...(swing ? ['Trend %'] : []),
      'Day change %',
      '7-day change %',
      'Volume',
      'Volume compared with',
      'Market cap in crore',
      'Price at the close',
      'Removed',
      'Removed at',
      'Trades',
      'Profit after charges',
    ],
    list.stocks.map((stock) => {
      const own = trades.filter((trade) => trade.symbol === stock.symbol)
      return [
        stock.symbol,
        stock.name,
        stock.side === 'buy' ? 'Buy' : 'Sell',
        stamp(stock.joined_at),
        stock.price,
        ...(swing ? [stock.trend_pct] : []),
        stock.change_pct,
        stock.week_pct,
        stock.volume,
        stock.compared_volume,
        stock.market_cap === null ? null : Number((stock.market_cap / CRORE).toFixed(2)),
        stock.day_close,
        stock.removed ? 'Yes' : 'No',
        stock.removed ? stamp(stock.removed_at) : '',
        own.length,
        own.length > 0 ? Number(own.reduce((sum, trade) => sum + trade.net, 0).toFixed(2)) : null,
      ]
    })
  )
}
