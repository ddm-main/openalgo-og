import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { PastTest, SetupResult, TestResult, Totals } from '@/api/trade-setups'
import { installBlobText } from '@/test/axiosAnswer'
import { renderWithQuery } from '@/test/queryRender'
import { savedFiles } from '@/test/savedFiles'
import { fireEvent, screen, userEvent, waitFor, within } from '@/test/test-utils'
import { savedSetup, settings } from './setupFixture'
import Tests from './Tests'

const api = vi.hoisted(() => ({
  setups: vi.fn(),
  tests: vi.fn(),
  test: vi.fn(),
  startTest: vi.fn(),
  add: vi.fn(),
  stopTest: vi.fn(),
  removeTest: vi.fn(),
  playDay: vi.fn(),
  dayPrices: vi.fn(),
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

const setups = [savedSetup(1, 'First'), savedSetup(2, 'Second')]

const past = (changes: Partial<PastTest> = {}): PastTest => ({
  id: 5,
  request: { setups, days: 10, symbols: [], worse_pct: 0.05 },
  status: 'done',
  stage: '',
  done: 0,
  total: 0,
  problem: null,
  started_at: '2026-12-26T10:00:00+05:30',
  finished_at: '2026-12-26T10:05:00+05:30',
  ...changes,
})

const none: Totals = {
  trades: 0,
  net: 0,
  gross: 0,
  charges: 0,
  wins: 0,
  win_rate: null,
  average_win: null,
  average_loss: null,
  profit_factor: null,
  largest_fall: 0,
  losing_row: 0,
}

const setupResult = (name: string, changes: Partial<SetupResult> = {}): SetupResult => ({
  name,
  all: none,
  earlier: none,
  latest: none,
  latest_from: '2026-12-22',
  days: [{ date: '2026-12-22', trades: 0, wins: 0, net: 0, ended: null }],
  stocks: [],
  exits: [],
  sides: [],
  hours: [],
  missed: [],
  trades: [],
  ...changes,
})

const traded = setupResult('First', {
  all: { ...none, trades: 1, wins: 1, net: 1234, charges: 40, win_rate: 100 },
  days: [{ date: '2026-12-22', trades: 1, wins: 1, net: 1234, ended: 'stops' }],
  exits: [{ reason: 'target', trades: 1, wins: 1, net: 1234 }],
  missed: [{ reason: 'open', count: 3 }],
  trades: [
    {
      symbol: 'ABC',
      side: 'buy',
      entry_time: 1_797_912_000, // 22 December, 9:30 am
      entry_price: 100,
      quantity: 10,
      stop: 99,
      target: 102,
      exits: [{ time: 1_797_912_300, price: 102, quantity: 10, reason: 'target' }],
      gross: 1274,
      charges: 40,
      net: 1234,
    },
  ],
})

const result: TestResult = {
  from: '2026-12-10',
  to: '2026-12-24',
  days: 10,
  listed: [2],
  stocks: 2,
  setups: [traded, setupResult('Second')],
}

function serve(tests: PastTest[]) {
  api.tests.mockResolvedValue({
    tests,
    most_days: 60,
    most_swing_days: 500,
    most_setups: 4,
    most_symbols: 50,
    most_replay_days: 5,
    fewest_compared_days: 30,
  })
}

beforeEach(() => {
  window.history.replaceState(null, '', '/stock-trading/tests')
  vi.clearAllMocks()
  api.setups.mockImplementation(async (kind: string) => ({
    setups: kind === 'swing' ? [savedSetup(7, 'Daily trend')] : setups,
    settings,
  }))
  api.test.mockResolvedValue({ ...past(), result })
  serve([])
})

const tab = (name: string) => userEvent.click(screen.getByRole('tab', { name }))

/** The page with the form of a new test open. */
async function openForm(section: 'stock' | 'option' = 'stock') {
  renderWithQuery(<Tests section={section} />)
  await userEvent.click(await screen.findByRole('button', { name: 'New test' }))
}

describe('Tests', () => {
  it('adds the trades up by the hour they opened in', async () => {
    const hours = [
      { hour: 9, trades: 3, wins: 1, net: -200 },
      { hour: 12, trades: 2, wins: 2, net: 350 },
    ]
    api.test.mockResolvedValue({ ...past(), result: { ...result, setups: [{ ...traded, hours }] } })
    serve([past()])
    renderWithQuery(<Tests section="stock" />, { route: '/stock-trading/tests?test=5' })
    await userEvent.click(await screen.findByRole('tab', { name: 'What made the result' }))
    const table = within(screen.getByRole('table', { name: 'By time of entry' }))
    expect(table.getByRole('row', { name: /9 am to 10 am 3 1 -200/ })).toBeVisible()
    expect(table.getByRole('row', { name: /12 pm to 1 pm 2 2 350/ })).toBeVisible()
  })

  it('leaves the hours out when every trade opened in the same one', async () => {
    api.test.mockResolvedValue({
      ...past(),
      result: {
        ...result,
        setups: [{ ...traded, hours: [{ hour: 9, trades: 5, wins: 3, net: 150 }] }],
      },
    })
    serve([past()])
    renderWithQuery(<Tests section="stock" />, { route: '/stock-trading/tests?test=5' })
    await userEvent.click(await screen.findByRole('tab', { name: 'What made the result' }))
    expect(screen.getByRole('heading', { name: 'Buying and selling' })).toBeVisible()
    expect(screen.queryByRole('table', { name: 'By time of entry' })).toBeNull()
  })

  it("saves a test's trades for Excel", async () => {
    installBlobText()
    const files = savedFiles()
    api.test.mockResolvedValue({ ...past(), result: { ...result, setups: [traded] } })
    serve([past()])
    renderWithQuery(<Tests section="stock" />, { route: '/stock-trading/tests?test=5' })
    await userEvent.click(await screen.findByRole('tab', { name: 'Every trade' }))
    await userEvent.click(screen.getByRole('button', { name: 'Download every trade for Excel' }))
    expect(files.map((file) => file.name)).toEqual(['past-test-2026-12-10-to-2026-12-24.csv'])
    const [headers, trade] = await files[0].lines()
    expect(headers).toMatch(/^Strategy,Mode,Symbol,Side,Quantity,Entry time/)
    expect(trade).toMatch(/^First,Past test,ABC,Buy,10,2026-12-22 /)
  })

  it('shows all strategies together first, then each one alone', async () => {
    const { name: _name, ...both } = traded
    const trade = { ...traded.trades[0], setup: 'Second' }
    api.test.mockResolvedValue({
      ...past(),
      result: { ...result, together: { ...both, trades: [trade] } },
    })
    serve([past()])
    renderWithQuery(<Tests section="stock" />, { route: '/stock-trading/tests?test=5' })
    expect(await screen.findByRole('radio', { name: 'All together' })).toBeChecked()
    const trades = screen.getByRole('table', { name: 'Trades of the day' })
    expect(within(trades).getByText('Second')).toBeVisible()
    await tab('Strategies compared')
    const table = screen.getByRole('table', { name: 'Strategies compared' })
    expect(within(table).getByRole('columnheader', { name: 'All together' })).toBeVisible()
  })

  it('names the stock days left out with both figures', async () => {
    api.test.mockResolvedValue({
      ...past(),
      result: {
        ...result,
        cautions: ['pe'],
        checks: {
          checked: 20,
          unchecked: 3,
          volume_off: 0,
          left_out: [{ symbol: 'TCS', date: '2026-12-24', what: 'high', broker: 105.5, nse: 110 }],
          left_out_count: 1,
          rough: 0,
        },
      },
    })
    serve([past()])
    renderWithQuery(<Tests section="stock" />, { route: '/stock-trading/tests?test=5' })
    await userEvent.click(await screen.findByRole('tab', { name: 'Price checks' }))
    const table = screen.getByRole('table', { name: 'Days left out' })
    expect(within(table).getByRole('row', { name: /TCS.*Highest price.*105.5.*110/ })).toBeVisible()
    expect(screen.getByText(/19 of 20 stock days agreed/)).toBeVisible()
    expect(screen.getByText(/3 stock days could not be compared/)).toBeVisible()
    expect(screen.getByText(/latest company file for every past day/)).toBeVisible()
  })

  it("asks for the chosen strategies on each day's list", async () => {
    api.startTest.mockResolvedValue(5)
    await openForm()
    await userEvent.click(screen.getByRole('checkbox', { name: 'Second' }))
    fireEvent.change(screen.getByLabelText(/Trading days/), { target: { value: '20' } })
    await userEvent.click(screen.getByRole('button', { name: 'Start test' }))
    await waitFor(() =>
      expect(api.startTest).toHaveBeenCalledWith({
        setup_ids: [1],
        days: 20,
        symbols: [],
        worse_pct: 0.05,
      })
    )
  })

  it('keeps option tests in the option section, with no stocks to choose', async () => {
    const option = past({ id: 9, request: { ...past().request, kind: 'option' } })
    serve([option, past()])
    api.test.mockResolvedValue({
      ...option,
      result: {
        ...result,
        cautions: ['spread'],
        setups: [
          {
            ...traded,
            trades: [{ ...traded.trades[0], symbol: 'NIFTY29DEC2625050CE', judged_on: 'NIFTY' }],
          },
        ],
        checks: {
          checked: 4,
          unchecked: 0,
          volume_off: 0,
          left_out: [],
          left_out_count: 0,
          days_left_out: [{ date: '2026-12-22', why: 'expired' }],
          rough: 0,
        },
      },
    })
    renderWithQuery(<Tests section="option" />, {
      route: '/option-trading/past-tests?test=9',
    })
    expect(api.setups).toHaveBeenCalledWith('option')
    const trades = await screen.findByRole('table', { name: 'Trades of the day' })
    expect(within(trades).getAllByText('NIFTY')).toHaveLength(2)
    await tab('Price checks')
    expect(screen.getByText(/22 Dec was left out/)).toBeVisible()
    expect(screen.getByText(/gap between them was not applied/)).toBeVisible()
    expect(screen.getByText(/4 of 4 option days agreed/)).toBeVisible()
    await userEvent.click(screen.getByRole('button', { name: 'All tests' }))
    const list = screen.getByRole('table', { name: 'Past tests' })
    expect(within(list).getAllByRole('button')).toHaveLength(1)
    await userEvent.click(screen.getByRole('button', { name: 'New test' }))
    expect(screen.queryByRole('radio', { name: 'Stocks I choose' })).toBeNull()
    expect(screen.queryByRole('radio', { name: 'Every entry rule' })).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Start test' }))
    await waitFor(() =>
      expect(api.startTest).toHaveBeenCalledWith({
        setup_ids: [1, 2],
        days: 5,
        symbols: [],
        worse_pct: 0.5,
      })
    )
  })

  it('leaves option tests out of the stock section', async () => {
    serve([past({ request: { ...past().request, kind: 'option' } })])
    renderWithQuery(<Tests section="stock" />, { route: '/stock-trading/tests?test=5' })
    expect(await screen.findByText('No past tests yet')).toBeVisible()
    expect(api.test).not.toHaveBeenCalled()
  })

  it('does not fall back to the filters when no stock was typed', async () => {
    await openForm()
    await userEvent.click(screen.getByRole('radio', { name: 'Stocks I choose' }))
    await userEvent.click(screen.getByRole('button', { name: 'Start test' }))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Type at least one stock.'))
    expect(api.startTest).not.toHaveBeenCalled()
    fireEvent.change(screen.getByLabelText('Stocks to test'), {
      target: { value: 'RELIANCE, SBIN' },
    })
    await userEvent.click(screen.getByRole('button', { name: 'Start test' }))
    await waitFor(() =>
      expect(api.startTest).toHaveBeenCalledWith(
        expect.objectContaining({ symbols: ['RELIANCE', 'SBIN'] })
      )
    )
  })

  it('tests strategies that hold for days apart, over more days', async () => {
    await openForm()
    await userEvent.click(screen.getByRole('checkbox', { name: 'Daily trend (for some days)' }))
    expect(screen.getByRole('checkbox', { name: 'First' })).not.toBeChecked()
    expect(screen.getByLabelText('Trading days (up to 500)')).toHaveValue(250)
    await userEvent.click(screen.getByRole('button', { name: 'Start test' }))
    await waitFor(() =>
      expect(api.startTest).toHaveBeenCalledWith(
        expect.objectContaining({ setup_ids: [7], days: 250 })
      )
    )
  })

  it('leaves hidden strategies out of a new test', async () => {
    api.setups.mockImplementation(async (kind: string) => ({
      setups: kind === 'swing' ? [] : [setups[0], { ...setups[1], hidden: true }],
      settings,
    }))
    await openForm()
    expect(screen.getAllByRole('checkbox')).toHaveLength(1)
    expect(screen.getByRole('checkbox', { name: 'First' })).toBeChecked()
  })

  it('shows how far a running test is, and stops it', async () => {
    serve([past({ status: 'running', stage: 'Downloading past prices', done: 3, total: 40 })])
    renderWithQuery(<Tests section="stock" />)
    expect(await screen.findByText(/3 of 40 stocks/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'New test' }))
    expect(screen.getByRole('button', { name: 'Start test' })).toBeDisabled()
    await userEvent.click(screen.getByRole('button', { name: 'Close' }))
    await userEvent.click(screen.getByRole('button', { name: 'Stop test' }))
    await waitFor(() => expect(api.stopTest).toHaveBeenCalledWith(5))
  })

  it('compares the strategies, with a dash for a figure there is none of', async () => {
    serve([past()])
    renderWithQuery(<Tests section="stock" />, { route: '/stock-trading/tests?test=5' })
    await userEvent.click(await screen.findByRole('tab', { name: 'Strategies compared' }))
    const table = screen.getByRole('table', { name: 'Strategies compared' })
    const row = within(table).getByRole('row', { name: /Trades won/ })
    const [, first, second] = within(row).getAllByRole('cell')
    expect(first).toHaveTextContent('100%')
    expect(second).not.toHaveTextContent('0')
    const net = within(table).getByRole('row', { name: /Profit after charges/ })
    expect(net).toHaveTextContent('1,234')
  })

  it('names why trades closed, why a day ended and what was missed', async () => {
    serve([past()])
    renderWithQuery(<Tests section="stock" />, { route: '/stock-trading/tests?test=5' })
    await userEvent.click(await screen.findByRole('radio', { name: 'First' }))
    const trades = screen.getByRole('table', { name: 'Trades of the day' })
    expect(within(trades).getByText('102.00', { selector: 'td:nth-child(4) span' })).toBeVisible()
    expect(within(trades).getByText(/^Target, /)).toBeVisible()
    expect(screen.getByText(/New trades stopped: Stop losses hit/)).toBeVisible()
    expect(screen.getByText(/Fewer than 30 trades say little/)).toBeVisible()
    await tab('What made the result')
    expect(screen.getByText('Too many trades open')).toBeVisible()
    await userEvent.click(screen.getByRole('radio', { name: 'Second' }))
    await tab('By day')
    expect(screen.queryByRole('table', { name: 'Trades of the day' })).toBeNull()
  })

  it('shows why a test did not finish', async () => {
    const failed = past({ status: 'failed', problem: 'Your broker is not logged in.' })
    serve([failed])
    api.test.mockResolvedValue({ ...failed, result: null })
    renderWithQuery(<Tests section="stock" />, { route: '/stock-trading/tests?test=5' })
    expect(await screen.findByText('Your broker is not logged in.')).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Result' })).toBeNull()
  })

  it('shows what each day made on a calendar, and the trades of the day chosen', async () => {
    const other = {
      ...traded.trades[0],
      symbol: 'XYZ',
      entry_time: 1_797_998_400,
      net: -50,
    }
    const both = {
      ...traded,
      days: [...traded.days, { date: '2026-12-23', trades: 1, wins: 0, net: -50, ended: null }],
      trades: [...traded.trades, other],
    }
    serve([past()])
    api.test.mockResolvedValue({ ...past(), result: { ...result, setups: [both] } })
    renderWithQuery(<Tests section="stock" />, { route: '/stock-trading/tests?test=5' })
    // The last day that traded is shown first.
    expect(await screen.findByRole('region', { name: '23 December 2026' })).toHaveTextContent('XYZ')
    expect(
      screen.getByRole('button', { name: '23 December 2026, loss of ₹50, 0 of 1 trades won' })
    ).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: '24 December 2026' })).toBeDisabled()
    await userEvent.click(
      screen.getByRole('button', { name: '22 December 2026, profit of ₹1,234, 1 of 1 trades won' })
    )
    const day = screen.getByRole('region', { name: '22 December 2026' })
    expect(day).toHaveTextContent('ABC')
    expect(day).not.toHaveTextContent('XYZ')
  })

  it('opens no test until one is chosen', async () => {
    serve([past()])
    renderWithQuery(<Tests section="stock" />, { route: '/stock-trading/tests' })
    expect(await screen.findByRole('table', { name: 'Past tests' })).toBeVisible()
    expect(api.test).not.toHaveBeenCalled()
  })

  it('lists every test with what it found, and opens the one a link asks for', async () => {
    const summary = {
      from: '2026-12-10',
      to: '2026-12-24',
      days: 10,
      stocks: 2,
      setups: [],
      all: { ...none, name: '', trades: 8, wins: 2, net: -900 },
      by_day: [],
    }
    serve([past({ id: 6 }), past({ summary })])
    renderWithQuery(<Tests section="stock" />)
    const table = await screen.findByRole('table', { name: 'Past tests' })
    const row = within(table).getByRole('row', { name: /10 Dec to 24 Dec 2026 \(10\)/ })
    expect(row).toHaveTextContent('2 of 8 (25%)')
    expect(row).toHaveTextContent('-₹900')
    await userEvent.click(within(row).getByRole('button'))
    expect(await screen.findByRole('tab', { name: 'By day' })).toBeVisible()
    expect(api.test.mock.calls).toEqual([[5]])
    await userEvent.click(screen.getByRole('button', { name: 'All tests' }))
    expect(screen.getByRole('table', { name: 'Past tests' })).toBeVisible()
  })

  it('keeps unfinished tests and played days behind the filter', async () => {
    const replay = { ...past().request, replay: true }
    serve([past({ id: 8, request: replay }), past({ id: 7, status: 'failed' }), past()])
    renderWithQuery(<Tests section="stock" />)
    const rows = async () =>
      within(await screen.findByRole('table', { name: 'Past tests' })).getAllByRole('button')
    expect(await rows()).toHaveLength(1)
    await userEvent.selectOptions(screen.getByLabelText('Show'), 'Stopped or not finished (1)')
    expect(screen.getByText('Did not finish')).toBeVisible()
    await userEvent.selectOptions(screen.getByLabelText('Show'), 'Days played (1)')
    expect(await rows()).toHaveLength(1)
    expect(screen.queryByText('Did not finish')).toBeNull()
  })

  it('plays the day looked at, and goes back to its test', async () => {
    const replay = past({ id: 8, request: { ...past().request, replay: true } })
    serve([past()])
    api.playDay.mockImplementation(async () => {
      serve([replay, past()])
      return 8
    })
    renderWithQuery(<Tests section="stock" />, { route: '/stock-trading/tests?test=5' })
    await userEvent.click(await screen.findByRole('radio', { name: 'First' }))
    api.test.mockResolvedValue({
      ...replay,
      result: {
        ...result,
        account: { money: 100_000, most_open: 5, loss: 1500 },
        setups: [{ ...traded, replay: [{ date: '2026-12-22', events: [] }] }],
      },
    })
    await userEvent.click(screen.getByRole('button', { name: 'Play this day' }))
    expect(await screen.findByRole('button', { name: 'Play' })).toBeVisible()
    expect(api.playDay.mock.calls).toEqual([[5, '2026-12-22']])
    await userEvent.click(screen.getByRole('button', { name: 'Back to the test' }))
    expect(await screen.findByRole('button', { name: 'Play this day' })).toBeVisible()
  })

  it('says why a day could not be played', async () => {
    serve([past()])
    api.playDay.mockRejectedValue(new Error('A test is already running.'))
    renderWithQuery(<Tests section="stock" />, { route: '/stock-trading/tests?test=5' })
    await userEvent.click(await screen.findByRole('button', { name: 'Play this day' }))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('A test is already running.'))
    expect(screen.getByRole('tab', { name: 'By day' })).toBeVisible()
  })

  it('plays a swing test day by day', async () => {
    const request = { ...past().request, replay: true, kind: 'swing' as const }
    const replay = past({ id: 8, request })
    serve([replay])
    const first = traded.trades[0].entry_time
    const next = first + 86_400
    const told = { symbol: 'ABC', side: 'buy' as const, quantity: 10 }
    api.dayPrices.mockResolvedValue({
      time: [first],
      open: [100],
      high: [100],
      low: [100],
      close: [100],
      volume: [1],
    })
    api.test.mockResolvedValue({
      ...replay,
      result: {
        ...result,
        account: { money: 100_000, most_open: 5, loss: 1500 },
        setups: [
          {
            ...traded,
            trades: [
              { ...traded.trades[0], exits: [{ ...traded.trades[0].exits[0], time: next }] },
            ],
            replay: [
              {
                date: '2026-12-22',
                events: [{ ...told, time: first, kind: 'opened', price: 100, why: 'it rose' }],
              },
              {
                date: '2026-12-23',
                events: [
                  { ...told, time: next, kind: 'closed', price: 102, reason: 'target', net: 1234 },
                ],
              },
            ],
          },
        ],
      },
    })
    renderWithQuery(<Tests section="stock" />, { route: '/stock-trading/tests?test=8' })
    await userEvent.click(await screen.findByRole('button', { name: 'Next day' }))
    const decisions = screen.getByRole('table', { name: 'Decisions' })
    expect(within(decisions).getByRole('row', { name: /22 Dec ABC Buy 10/ })).toBeVisible()
    expect(screen.getByRole('table', { name: 'Open trades' })).toBeVisible()
    expect(api.dayPrices).toHaveBeenCalledWith(8, '2026-12-23', 'ABC')
    await userEvent.click(screen.getByRole('button', { name: 'Next day' }))
    expect(within(decisions).getByRole('row', { name: /23 Dec ABC Closed 10/ })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Next day' })).toBeDisabled()
  })

  it('opens the form with the strategy a link names, and tests up to a chosen day', async () => {
    api.startTest.mockResolvedValue(7)
    renderWithQuery(<Tests section="stock" />, { route: '/stock-trading/tests?new=2' })
    expect(await screen.findByRole('checkbox', { name: 'Second' })).toBeChecked()
    expect(screen.getByRole('checkbox', { name: 'First' })).not.toBeChecked()
    fireEvent.change(screen.getByLabelText(/Trading days/), { target: { value: '1' } })
    fireEvent.change(screen.getByLabelText(/Last day/), { target: { value: '2026-12-23' } })
    await userEvent.click(screen.getByRole('button', { name: 'Start test' }))
    await waitFor(() =>
      expect(api.startTest).toHaveBeenCalledWith({
        setup_ids: [2],
        days: 1,
        symbols: [],
        worse_pct: 0.05,
        last_day: '2026-12-23',
      })
    )
  })

  it('asks for one strategy with every entry rule, over every day it can have', async () => {
    api.startTest.mockResolvedValue(6)
    await openForm()
    await userEvent.click(screen.getByRole('radio', { name: 'Every entry rule' }))
    expect(screen.queryByRole('checkbox')).toBeNull()
    await userEvent.selectOptions(screen.getByLabelText('Strategy'), 'Second')
    await userEvent.click(screen.getByRole('button', { name: 'Start test' }))
    await waitFor(() =>
      expect(api.startTest).toHaveBeenCalledWith({
        setup_ids: [2],
        days: 60,
        symbols: [],
        worse_pct: 0.05,
        compare: true,
      })
    )
  })

  it('shows which entry rules to leave out and saves one as a strategy', async () => {
    const totals = (net: number, trades = 40): Totals => ({ ...none, net, trades, win_rate: 50 })
    const rule = (name: string, net: number, doubts: string[] = [], own = false) => ({
      rule: name.toLowerCase(),
      name,
      own,
      config: setups[0].config,
      doubts,
      without_best: net - 100,
      all: totals(net),
      earlier: totals(net - 50, 30),
      latest: totals(50, 10),
      latest_from: '2026-12-01',
    })
    const compare = past({ request: { ...past().request, setups: [setups[0]], compare: true } })
    serve([compare])
    api.test.mockResolvedValue({
      ...compare,
      result: {
        from: '2026-10-01',
        to: '2026-12-24',
        days: 60,
        stocks: 2,
        setups: [],
        compared: {
          rules: [
            rule('VWAP', 5000),
            rule('MACD', 900, ['few', 'lucky']),
            rule('RSI', -300, ['loses'], true),
          ],
          untried: [{ name: 'Supertrend', problem: 'It does not fit.' }],
        },
      },
    })
    renderWithQuery(<Tests section="stock" />, { route: '/stock-trading/tests?test=5' })
    const table = await screen.findByRole('table', { name: 'Every entry rule' })
    expect(within(table).getByRole('row', { name: /VWAP/ })).toHaveTextContent(
      'Worth trying in Sandbox'
    )
    expect(within(table).getByRole('row', { name: /MACD/ })).toHaveTextContent(
      'Leave out: fewer than 30 trades, its two best trades made all of its profit'
    )
    expect(screen.getByText(/1 of 3 entry rules passed every check/)).toBeVisible()
    expect(screen.getByText('Supertrend was not tried. It does not fit.')).toBeVisible()
    expect(screen.queryByRole('tab', { name: 'Strategies compared' })).toBeNull()
    // The rule the strategy already has is saved already.
    expect(screen.queryByRole('button', { name: 'Save RSI as a strategy' })).toBeNull()
    api.add.mockResolvedValue(9)
    await userEvent.click(screen.getByRole('button', { name: 'Save VWAP as a strategy' }))
    await waitFor(() =>
      expect(api.add).toHaveBeenCalledWith('stock', 'VWAP, from First', setups[0].config)
    )
  })
})
