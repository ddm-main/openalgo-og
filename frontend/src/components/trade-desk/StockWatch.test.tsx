import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { DeskTrade, Watch } from '@/api/trade-desk'
import { renderWithQuery } from '@/test/queryRender'
import { refusal } from '@/test/refusal'
import { screen, userEvent, waitFor, within } from '@/test/test-utils'
import { StockWatch, StrategyWatch } from './StockWatch'
import { levelsOf, marksOf, openingRange } from './watchMarks'

const api = vi.hoisted(() => ({ watch: vi.fn(), desk: vi.fn() }))
vi.mock('@/api/trade-desk', async (original) => ({
  ...(await original<typeof import('@/api/trade-desk')>()),
  tradeDeskApi: api,
}))
// Drawing needs a canvas; what is drawn is checked through marksOf and levelsOf.
vi.mock('./WatchChart', () => ({ WatchChart: () => null, lineToken: () => '--chart-1' }))

const at = (clock: string) => `2026-12-28T${clock}:00+05:30`
const start = Date.parse(at('10:00')) / 1000

const watch: Watch = {
  symbol: 'SBIN',
  strategy: 'EMA',
  kind: 'stock',
  minutes: 5,
  day: '2026-12-28',
  day_starts: start,
  view_from: start,
  candles: {
    time: [start, start + 300, start + 600],
    open: [100, 101, 102],
    high: [101, 102, 103],
    low: [99, 100, 101],
    close: [101, 102, 102],
    volume: [1, 1, 1],
  },
  lines: [{ label: 'EMA 10', pane: 'price', values: [null, 100, 101] }],
  signals: [
    {
      time: start,
      at: at('10:05'),
      side: 'sell',
      price: 101,
      why: 'the 10 EMA crossed below the 50 EMA',
      traded: false,
      said: 'Not traded: the stock joined the list later, at 13:30.',
    },
  ],
  trades: [],
  conditions: [
    {
      label: 'Moving average crossover',
      starts: true,
      now: 'EMA 10 101.00',
      buy: { needs: 'the 10 EMA above the 50 EMA', met: true },
      sell: { needs: 'the 10 EMA below the 50 EMA', met: false },
    },
  ],
  agrees: 'buy',
  listed_for: 'both',
  running: ['sandbox'],
  next: {
    closes_at: at('10:20'),
    may_buy: true,
    may_sell: true,
    buy_above: null,
    sell_below: 98.5,
  },
  first_entry: '09:30',
  last_entry: '14:30',
}

const trade = {
  id: 1,
  symbol: 'SBIN',
  action: 'SELL',
  quantity: 14,
  entry_price: 101,
  exit_price: null,
  stop: 103,
  target: 95,
  money: 14,
  opened_at: at('10:06'),
  closed_at: null,
  exit_reason: null,
} as DeskTrade

const colours = { up: 'green', down: 'red', quiet: 'grey' }

beforeEach(() => {
  vi.clearAllMocks()
  api.watch.mockResolvedValue(watch)
})

const next = async () => (await screen.findByText('What happens next')).parentElement

describe('StrategyWatch', () => {
  it('says what would start the next trade, and why a signal was not traded', async () => {
    renderWithQuery(<StrategyWatch setupId={3} symbol="SBIN" day={null} />)
    expect(await next()).toHaveTextContent('Sells if the next candle closes below 98.50.')
    expect(await next()).toHaveTextContent('The buy signal has already come')
    const signals = screen.getByRole('table', { name: 'Signals' })
    expect(signals).toHaveTextContent('the stock joined the list later, at 13:30')
    const [, rule] = within(screen.getByRole('table', { name: 'Entry rules now' })).getAllByRole(
      'row'
    )
    expect(rule).toHaveTextContent('Yesthe 10 EMA above the 50 EMA')
    expect(api.watch).toHaveBeenCalledWith(3, 'SBIN', null)
  })

  it.each<[string, Partial<Watch>, string]>([
    ['is not running', { running: [] }, 'This strategy is not running'],
    ['does not have the stock on its list', { listed_for: '' }, "not on today's list"],
    ['is past its last entry', { next: null }, 'takes trades until 14:30'],
    ['has a trade open', { trades: [trade] }, 'A trade is open.'],
  ])('says so when the strategy %s', async (_name, changes, words) => {
    api.watch.mockResolvedValue({ ...watch, ...changes })
    renderWithQuery(<StrategyWatch setupId={3} symbol="SBIN" day={null} />)
    expect(await next()).toHaveTextContent(words)
  })

  it('leaves what happens next out of a past day', async () => {
    renderWithQuery(<StrategyWatch setupId={3} symbol="SBIN" day="2026-12-24" />)
    await screen.findByRole('table', { name: 'Signals' })
    expect(screen.queryByText('What happens next')).toBeNull()
  })

  it('says why a chart cannot be shown', async () => {
    api.watch.mockRejectedValue(refusal('Log in to your broker.'))
    renderWithQuery(<StrategyWatch setupId={3} symbol="SBIN" day={null} />)
    expect(await screen.findByText('Log in to your broker.')).toBeVisible()
  })
})

describe('StockWatch', () => {
  it('starts with the strategy that is running, and shows another when it is chosen', async () => {
    api.desk.mockResolvedValue({
      runs: [{ setup_id: 2 }],
      setups: [
        { id: 1, name: 'Range' },
        { id: 2, name: 'EMA' },
      ],
    })
    renderWithQuery(<StockWatch symbol="SBIN" kinds={['stock']} day={null} />)
    await userEvent.selectOptions(await screen.findByLabelText('Strategy'), 'Range')
    await waitFor(() => expect(api.watch).toHaveBeenLastCalledWith(1, 'SBIN', null))
    expect(api.watch).toHaveBeenCalledWith(2, 'SBIN', null)
  })
})

describe('what is drawn', () => {
  it('marks a signal quietly, and each fill at the candle it came in', () => {
    const closed = { ...trade, closed_at: at('10:14') }
    const marks = marksOf({ ...watch, trades: [closed] }, colours)
    expect(marks.map(({ time, text, shape, color }) => [time, text, shape, color])).toEqual([
      [start, 'Sell signal', 'circle', 'grey'],
      [start + 300, 'Sold', 'arrowDown', 'red'],
      [start + 600, 'Closed', 'arrowUp', 'green'],
    ])
  })

  it('draws where the next trade starts, or the levels of the open one', () => {
    expect(levelsOf(watch, colours).map(({ label, price }) => [label, price])).toEqual([
      ['Sells below', 98.5],
    ])
    const open = levelsOf({ ...watch, trades: [trade] }, colours)
    expect(open.map(({ label, price }) => [label, price])).toEqual([
      ['Entry', 101],
      ['Stop loss', 103],
      ['Target', 95],
    ])
  })
})

describe('openingRange', () => {
  it('opens on the last sessions and leaves the earlier candles to scroll to', () => {
    expect(openingRange({ ...watch, view_from: start + 300 })).toEqual({ from: 1, to: 5 })
  })

  it('opens on every candle when all of them are in view', () => {
    expect(openingRange(watch)).toEqual({ from: 0, to: 5 })
  })
})
