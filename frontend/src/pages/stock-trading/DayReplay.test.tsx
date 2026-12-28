import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { PastTest, SetupResult, TestResult, Totals } from '@/api/trade-setups'
import { opensAt } from '@/components/day-replay/playback'
import { renderWithQuery } from '@/test/queryRender'
import { fireEvent, screen, userEvent, waitFor, within } from '@/test/test-utils'
import DayReplay from './DayReplay'
import { savedSetup, settings } from './setupFixture'

const api = vi.hoisted(() => ({
  setups: vi.fn(),
  tests: vi.fn(),
  test: vi.fn(),
  dayPrices: vi.fn(),
  startTest: vi.fn(),
  stopTest: vi.fn(),
  removeTest: vi.fn(),
}))
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))

vi.mock('@/api/trade-setups', async (original) => ({
  ...(await original<typeof import('@/api/trade-setups')>()),
  tradeSetupsApi: api,
}))
vi.mock('@/utils/toast', () => ({ showToast: toast }))
// jsdom has no canvas to draw on.
vi.mock('@/components/day-replay/ReplayChart', () => ({
  ReplayChart: ({ symbol }: { symbol: string }) => <p>Chart of {symbol}</p>,
}))

const DAY = '2026-12-24'
const OPENS = opensAt(DAY)
const setups = [savedSetup(1, 'First'), savedSetup(2, 'Second')]

const replay = (changes: Partial<PastTest> = {}): PastTest => ({
  id: 8,
  request: { setups: [setups[0]], days: 1, symbols: [], worse_pct: 0.05, replay: true },
  status: 'done',
  stage: '',
  done: 0,
  total: 0,
  problem: null,
  started_at: '2026-12-26T10:00:00+05:30',
  finished_at: '2026-12-26T10:05:00+05:30',
  ...changes,
})

const totals: Totals = {
  trades: 1,
  net: 180,
  gross: 200,
  charges: 20,
  wins: 1,
  win_rate: 100,
  average_win: 180,
  average_loss: null,
  profit_factor: null,
  largest_fall: 0,
  losing_row: 0,
}

const setup: SetupResult = {
  name: 'First',
  all: totals,
  earlier: null,
  latest: null,
  latest_from: null,
  days: [{ date: DAY, trades: 1, wins: 1, net: 180, ended: null }],
  stocks: [],
  exits: [],
  sides: [],
  hours: [],
  missed: [],
  trades: [
    {
      symbol: 'SBIN',
      side: 'buy',
      entry_time: OPENS + 120,
      entry_price: 100,
      why: 'the price broke above its opening range',
      quantity: 100,
      stop: 99,
      target: 102,
      exits: [{ time: OPENS + 300, price: 102, quantity: 100, reason: 'target' }],
      gross: 200,
      charges: 20,
      net: 180,
    },
  ],
  replay: [
    {
      date: DAY,
      events: [
        { time: OPENS, kind: 'watching', symbols: ['SBIN', 'TCS'] },
        {
          time: OPENS + 120,
          kind: 'opened',
          symbol: 'SBIN',
          side: 'buy',
          price: 100,
          quantity: 100,
          why: 'the price broke above its opening range',
        },
        {
          time: OPENS + 180,
          kind: 'skipped',
          symbol: 'TCS',
          side: 'sell',
          price: 50,
          reason: 'section_open',
          why: 'the price broke below its opening range',
        },
        {
          time: OPENS + 300,
          kind: 'closed',
          symbol: 'SBIN',
          side: 'buy',
          price: 102,
          quantity: 100,
          reason: 'target',
          net: 180,
        },
      ],
    },
  ],
}

const result: TestResult = {
  from: DAY,
  to: DAY,
  days: 1,
  listed: [2],
  stocks: 2,
  setups: [setup],
  account: { money: 100_000, most_open: 5, loss: 1500 },
}

function serve(tests: PastTest[]) {
  api.tests.mockResolvedValue({
    tests,
    most_days: 60,
    most_swing_days: 500,
    most_setups: 4,
    most_symbols: 50,
    most_replay_days: 5,
    most_replay_swing_days: 60,
    fewest_compared_days: 30,
  })
}

beforeEach(() => {
  vi.clearAllMocks()
  api.setups.mockResolvedValue({ setups, settings })
  api.test.mockResolvedValue({ ...replay(), result })
  api.dayPrices.mockResolvedValue({
    time: [0, 1, 2, 3, 4, 5].map((minute) => OPENS + minute * 60),
    open: [100, 100, 100, 101, 101, 102],
    high: [100, 100, 101, 101, 102, 102],
    low: [100, 100, 100, 101, 101, 102],
    close: [100, 100, 101, 101, 102, 102],
    volume: [1, 1, 1, 1, 1, 1],
  })
  serve([replay()])
})

const press = (name: string) => userEvent.click(screen.getByRole('button', { name }))

/** The page with the form of a new replay open. */
/** The page with its one replay chosen. */
async function openReplay() {
  renderWithQuery(<DayReplay />)
  await userEvent.selectOptions(await screen.findByLabelText('Replay to look at'), '8')
}

async function openForm(section: 'stock' | 'option' = 'stock') {
  renderWithQuery(<DayReplay section={section} />)
  await userEvent.click(await screen.findByRole('button', { name: 'New replay' }))
}

describe('DayReplay', () => {
  it('starts the day empty and adds each decision as its minute closes', async () => {
    await openReplay()
    expect(await screen.findByText('Nothing has happened yet.')).toBeVisible()
    expect(screen.getByText('No trades are open.')).toBeVisible()

    await press('Next decision')
    const decisions = screen.getByRole('table', { name: 'Decisions' })
    expect(within(decisions).getByText('SBIN, TCS')).toBeVisible()

    await press('Next decision')
    const row = within(decisions).getByRole('row', { name: /Buy 100 at 100.00/ })
    expect(row).toHaveTextContent('the price broke above its opening range. ₹10,000 used')
    const open = await screen.findByRole('table', { name: 'Open trades' })
    // Bought at 100, and the minute closed at 101.
    expect(await within(open).findByText('100.00', { selector: '.text-profit' })).toBeVisible()

    await press('Next decision')
    expect(within(decisions).getByText('Sell signal not traded')).toBeVisible()
    expect(within(decisions).getByText(/Most open trades reached/)).toBeVisible()

    await press('Next decision')
    expect(within(decisions).getByText('Target. Made ₹180 after charges')).toBeVisible()
    expect(screen.getByText('No trades are open.')).toBeVisible()
  })

  it('plays by itself until paused', async () => {
    await openReplay()
    await screen.findByText('Nothing has happened yet.')
    await userEvent.click(screen.getByRole('radio', { name: '300x' }))
    await press('Play')
    expect(await screen.findByRole('table', { name: 'Decisions' })).toBeVisible()
    await press('Pause')
    expect(screen.getByRole('button', { name: 'Play' })).toBeVisible()
  })

  it('stops at the close', async () => {
    await openReplay()
    await screen.findByText('Nothing has happened yet.')
    fireEvent.change(screen.getByRole('slider', { name: 'Time of day' }), {
      target: { value: '375' },
    })
    expect(screen.getByRole('button', { name: 'Play' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Next candle' })).toBeDisabled()
    await press('Start again')
    expect(screen.getByText('Nothing has happened yet.')).toBeVisible()
  })

  it('asks for a chosen day, and not before one is chosen', async () => {
    serve([])
    api.startTest.mockResolvedValue(9)
    await openForm()
    await userEvent.click(screen.getByRole('radio', { name: 'A day I choose' }))
    await press('Start replay')
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Choose a day.'))
    expect(api.startTest).not.toHaveBeenCalled()
    fireEvent.change(screen.getByLabelText('Day to replay'), { target: { value: DAY } })
    await press('Start replay')
    await waitFor(() =>
      expect(api.startTest).toHaveBeenCalledWith({
        setup_ids: [1, 2],
        days: 1,
        symbols: [],
        worse_pct: 0.05,
        replay: true,
        last_day: DAY,
      })
    )
  })

  it('plays a swing replay day by day', async () => {
    const swing = { ...replay().request, days: 2, kind: 'swing' as const }
    serve([replay({ request: swing })])
    const next = opensAt('2026-12-28')
    const told = setup.replay?.[0].events ?? []
    const days = [
      { date: DAY, events: told.slice(0, 2) },
      { date: '2026-12-28', events: [{ ...told[3], time: next + 600 }] },
    ]
    const trades = [
      { ...setup.trades[0], exits: [{ ...setup.trades[0].exits[0], time: next + 600 }] },
    ]
    api.test.mockResolvedValue({
      ...replay({ request: swing }),
      result: { ...result, setups: [{ ...setup, replay: days, trades }] },
    })
    await openReplay()
    await userEvent.click(await screen.findByRole('button', { name: 'Next day' }))
    const decisions = screen.getByRole('table', { name: 'Decisions' })
    expect(within(decisions).getByRole('row', { name: /24 Dec SBIN Buy 100/ })).toBeVisible()
    expect(screen.getByRole('table', { name: 'Open trades' })).toBeVisible()
    expect(api.dayPrices).toHaveBeenCalledWith(8, '2026-12-28', 'SBIN')
    await press('Next day')
    expect(within(decisions).getByRole('row', { name: /28 Dec SBIN Closed 100/ })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Next day' })).toBeDisabled()
  })

  it('asks for a number of days for swing strategies', async () => {
    serve([])
    api.startTest.mockResolvedValue(9)
    api.setups.mockImplementation(async (kind: string) => ({
      setups: kind === 'swing' ? [savedSetup(7, 'Daily trend')] : setups,
      settings,
    }))
    await openForm()
    await userEvent.click(screen.getByRole('radio', { name: 'Swing' }))
    expect(await screen.findByLabelText('Trading days (up to 60)')).toHaveValue(20)
    await press('Start replay')
    await waitFor(() =>
      expect(api.startTest).toHaveBeenCalledWith({
        setup_ids: [7],
        days: 20,
        symbols: [],
        worse_pct: 0.05,
        replay: true,
        last_day: null,
      })
    )
  })

  it('leaves ordinary past tests to their own page', async () => {
    serve([replay({ request: { ...replay().request, replay: false } })])
    renderWithQuery(<DayReplay />)
    expect(await screen.findByText('No replays yet')).toBeVisible()
  })

  it('replays options in the option section, and stocks stay out of it', async () => {
    serve([replay()])
    await openForm('option')
    expect(screen.getByText('No replays yet')).toBeInTheDocument()
    expect(api.setups).toHaveBeenCalledWith('option')
    expect(screen.queryByRole('radio', { name: 'Swing' })).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Start replay' }))
    await waitFor(() =>
      expect(api.startTest).toHaveBeenCalledWith(
        expect.objectContaining({ replay: true, days: 1, symbols: [], last_day: null })
      )
    )
  })
})
