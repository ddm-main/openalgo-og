import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { Desk, DeskDay, DeskRun, DeskTrade } from '@/api/trade-desk'
import { renderWithQuery } from '@/test/queryRender'
import { fireEvent, screen, userEvent, waitFor, within } from '@/test/test-utils'
import RunStrategies from './RunStrategies'

const api = vi.hoisted(() => ({
  desk: vi.fn(),
  check: vi.fn(),
  start: vi.fn(),
  stop: vi.fn(),
  close: vi.fn(),
  levels: vi.fn(),
  answer: vi.fn(),
  saveSettings: vi.fn(),
  saveStock: vi.fn(),
  review: vi.fn(),
  startReview: vi.fn(),
  days: vi.fn(),
  day: vi.fn(),
}))
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))

vi.mock('@/api/trade-desk', async (original) => ({
  ...(await original<typeof import('@/api/trade-desk')>()),
  tradeDeskApi: api,
}))
vi.mock('@/utils/toast', () => ({ showToast: toast }))

const run: DeskRun = {
  id: 5,
  kind: 'stock',
  setup_id: 1,
  name: 'Opening range',
  mode: 'sandbox',
  status: 'on',
  note: '',
  started_at: '2026-12-24T09:20:00+05:30',
  money: -120.5,
  trades: 2,
  stops: 1,
  ended: null,
}
const trade: DeskTrade = {
  id: 9,
  run_id: 5,
  mode: 'sandbox',
  symbol: 'SBIN',
  exchange: 'NSE',
  action: 'BUY',
  judged_on: 'SBIN',
  status: 'open',
  quantity: 100,
  held: 100,
  entry_price: 100,
  last_price: 101,
  amount: 10_000,
  risked: 100,
  why: 'Supertrend turned up',
  added: 0,
  stop: 99,
  target: 102,
  money: 99,
  charges: 1,
  exit_price: null,
  exit_reason: null,
  setup: 'Opening range',
  note: '',
  closing: false,
  opened_at: '2026-12-24T10:00:00+05:30',
  closed_at: null,
}
const base: Desk = {
  setups: [
    { id: 1, name: 'Opening range', kind: 'stock' },
    { id: 2, name: 'Daily trend', kind: 'swing' },
  ],
  runs: [],
  open: [],
  closed: [],
  events: [],
  settings: {
    total_on: true,
    total_loss: 1500,
    review_on: true,
    review_exit: false,
    total_close: false,
    live_stock: false,
    live_days: 10,
    live_profit: true,
    live_option: false,
    stock_money: 100_000,
    stock_open: 5,
    option_money: 100_000,
    option_open: 5,
    save_options: true,
    day_message: true,
    live_candles: true,
    skip_held: false,
  },
  overrides: [],
}

const good = { label: 'Broker', ok: true, words: 'Logged in.', needed: true }

beforeEach(() => {
  window.history.replaceState(null, '', '/stock-trading/run')
  vi.clearAllMocks()
  api.review.mockResolvedValue(null)
  api.days.mockResolvedValue([])
  api.day.mockResolvedValue([])
  for (const each of [api.start, api.stop, api.close, api.levels, api.answer]) {
    each.mockResolvedValue(undefined)
  }
})

async function open(changes: Partial<Desk> = {}, section: 'stock' | 'option' = 'stock') {
  api.desk.mockResolvedValue({ ...base, ...changes })
  renderWithQuery(<RunStrategies section={section} />)
  await screen.findByRole('button', { name: 'Past days' })
}

/** The same page, with one of its two panels open. */
async function openPanel(name: 'Start a strategy' | 'Settings', changes: Partial<Desk> = {}) {
  await open(changes)
  await userEvent.click(button(name))
}

const button = (name: string) => screen.getByRole('button', { name })

describe('RunStrategies', () => {
  it('checks a strategy and asks before it starts, from one button', async () => {
    api.check.mockResolvedValue({ ready: true, checks: [good] })
    await openPanel('Start a strategy')
    await userEvent.click(button('Start in Sandbox'))
    expect(api.check).toHaveBeenCalledWith(1, 'sandbox')
    const dialog = await screen.findByRole('dialog', {
      name: 'Start Opening range in Sandbox?',
    })
    expect(dialog).toHaveTextContent('may use ₹1,00,000 together and hold 5 trades at once')
    expect(dialog).toHaveTextContent('every strategy together loses ₹1,500')
    expect(api.start).not.toHaveBeenCalled()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Start in Sandbox' }))
    await waitFor(() => expect(api.start).toHaveBeenCalledWith(1, 'sandbox'))
  })

  it('checks and starts every strategy that is not already running', async () => {
    api.check.mockImplementation(async (id: number) => ({
      ready: true,
      checks: [good, { ...good, label: 'Money', words: `Enough for ${id}.` }],
    }))
    const third = { id: 3, name: 'Third', kind: 'stock' as const }
    await openPanel('Start a strategy', { setups: [...base.setups, third], runs: [run] })
    fireEvent.change(screen.getByLabelText('Strategy'), { target: { value: 'all' } })
    await userEvent.click(button('Check'))
    await waitFor(() => expect(button('Start in Sandbox')).toBeEnabled())
    expect(api.check.mock.calls).toEqual([
      [2, 'sandbox'],
      [3, 'sandbox'],
    ])
    await userEvent.click(button('Start in Sandbox'))
    const dialog = await screen.findByRole('dialog')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Start in Sandbox' }))
    await waitFor(() =>
      expect(api.start.mock.calls).toEqual([
        [2, 'sandbox'],
        [3, 'sandbox'],
      ])
    )
  })

  it('names the strategy that is not ready when all are checked', async () => {
    api.check.mockImplementation(async (id: number) => ({
      ready: id !== 2,
      checks: [id === 2 ? { ...good, ok: false, words: 'Log in first.' } : good],
    }))
    await openPanel('Start a strategy')
    fireEvent.change(screen.getByLabelText('Strategy'), { target: { value: 'all' } })
    await userEvent.click(button('Check'))
    const list = await screen.findByRole('list', { name: 'Ready check' })
    expect(list).toHaveTextContent('BrokerNot readyDaily trend: Log in first.')
  })

  it('says once what every strategy needs when all are checked', async () => {
    const alerts = { ...good, label: 'Alerts', ok: false, needed: false, words: 'Turn one on.' }
    api.check.mockResolvedValue({ ready: true, checks: [alerts] })
    await openPanel('Start a strategy')
    fireEvent.change(screen.getByLabelText('Strategy'), { target: { value: 'all' } })
    await userEvent.click(button('Check'))
    const list = await screen.findByRole('list', { name: 'Ready check' })
    expect(list).toHaveTextContent('AlertsLook at thisTurn one on.')
  })

  it('shows why a trade was opened, its amount and its risk', async () => {
    await open({ open: [trade] })
    expect(
      screen.getByText('Opened because Supertrend turned up. ₹10,000.00 used, ₹100.00 at risk')
    ).toBeVisible()
  })

  it('says when more of a trade was bought', async () => {
    await open({ open: [{ ...trade, added: 2 }] })
    expect(screen.getByText(/Bought more 2 times\. ₹10,000\.00 used/)).toBeVisible()
  })

  it('saves the money and the most open trades of each section', async () => {
    api.saveSettings.mockResolvedValue(undefined)
    await openPanel('Settings')
    fireEvent.change(screen.getByLabelText('Money for options in rupees'), {
      target: { value: '50000' },
    })
    fireEvent.change(screen.getByLabelText('Most open trades for stocks'), {
      target: { value: '4' },
    })
    await userEvent.click(button('Save settings'))
    await waitFor(() =>
      expect(api.saveSettings).toHaveBeenCalledWith({
        ...base.settings,
        option_money: 50_000,
        stock_open: 4,
      })
    )
  })

  it('does not start and says what is missing', async () => {
    api.check.mockResolvedValue({
      ready: false,
      checks: [
        good,
        { ...good, label: 'Money', ok: false, words: 'Add money first.' },
        { ...good, label: 'Alerts', ok: false, words: 'No alerts set up.', needed: false },
      ],
    })
    await openPanel('Start a strategy')
    await userEvent.click(button('Start in Sandbox'))
    const list = await screen.findByRole('list', { name: 'Ready check' })
    const rows = within(list).getAllByRole('listitem')
    expect(rows.map((row) => row.textContent)).toEqual([
      'BrokerReadyLogged in.',
      'MoneyNot readyAdd money first.',
      'AlertsLook at thisNo alerts set up.',
    ])
    expect(screen.queryByRole('dialog', { name: /in Sandbox\?/ })).toBeNull()
    expect(api.start).not.toHaveBeenCalled()
  })

  it('says that a running strategy uses its saved changes without a restart', async () => {
    await openPanel('Start a strategy', { runs: [run] })
    expect(screen.getByText(/already running in Sandbox\. Changes you save/)).toBeVisible()
    expect(button('Start in Sandbox')).toBeDisabled()
    await userEvent.click(screen.getByRole('radio', { name: 'Live' }))
    expect(button('Start in Live')).toBeEnabled()
  })

  it('asks for a new check when the strategy or the mode changes', async () => {
    api.check.mockResolvedValue({ ready: true, checks: [good] })
    await openPanel('Start a strategy')
    await userEvent.click(button('Check'))
    await screen.findByRole('list', { name: 'Ready check' })
    await userEvent.click(screen.getByRole('radio', { name: 'Live' }))
    expect(screen.queryByRole('list', { name: 'Ready check' })).toBeNull()
    await userEvent.click(button('Start in Live'))
    await screen.findByRole('heading', { name: 'Start Opening range with real money?' })
    expect(api.check.mock.calls).toEqual([
      [1, 'sandbox'],
      [1, 'live'],
    ])
    expect(api.start).not.toHaveBeenCalled()
  })

  it('starts in Live only after a second yes', async () => {
    api.check.mockResolvedValue({ ready: true, checks: [good] })
    await openPanel('Start a strategy')
    await userEvent.click(screen.getByRole('radio', { name: 'Live' }))
    await userEvent.click(button('Check'))
    await waitFor(() => expect(button('Start in Live')).toBeEnabled())
    await userEvent.click(button('Start in Live'))
    await screen.findByRole('heading', { name: 'Start Opening range with real money?' })
    expect(api.start).not.toHaveBeenCalled()
    // Only the dialog's own button is left to press; the page behind it is out of reach.
    await userEvent.click(button('Start in Live'))
    await waitFor(() => expect(api.start).toHaveBeenCalledWith(1, 'live'))
  })

  it('stops a strategy only after it is confirmed', async () => {
    await open({ runs: [run] })
    await userEvent.click(button('Stop Opening range'))
    expect(api.stop).not.toHaveBeenCalled()
    await userEvent.click(await screen.findByRole('button', { name: 'Stop and close trades' }))
    await waitFor(() => expect(api.stop).toHaveBeenCalledWith(5))
  })

  it.each([
    [{}, 'Watching for signals'],
    [{ ended: 'stops' }, 'No more trades today: Stop losses hit'],
    [{ note: 'No fresh candles for 1 of 2.' }, 'No fresh candles for 1 of 2.'],
    [{ status: 'stopping' }, 'Stopping and closing its trades'],
  ])('says what a strategy is doing: %o', async (change, words) => {
    await open({ runs: [{ ...run, ...change }] })
    expect(screen.getByRole('cell', { name: words })).toBeInTheDocument()
  })

  it('closes a trade', async () => {
    await open({ open: [trade] })
    await userEvent.click(button('Close SBIN'))
    await waitFor(() => expect(api.close).toHaveBeenCalledWith(9))
  })

  it('changes only the level that was typed', async () => {
    await open({ open: [trade] })
    await userEvent.click(button('Change SBIN'))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByRole('button', { name: 'Save' })).toBeDisabled()
    fireEvent.change(within(dialog).getByLabelText('Stop loss'), { target: { value: '99.5' } })
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(api.levels).toHaveBeenCalledWith(9, 99.5, null))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('keeps the change open when the server refuses it', async () => {
    api.levels.mockRejectedValue(new Error('The stop loss must be below the price.'))
    await open({ open: [trade] })
    await userEvent.click(button('Change SBIN'))
    fireEvent.change(await screen.findByLabelText('Stop loss'), { target: { value: '150' } })
    await userEvent.click(button('Save'))
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith('The stop loss must be below the price.')
    )
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })

  it('asks whether a position it cannot read is still held', async () => {
    await open({ open: [{ ...trade, status: 'check', note: 'The broker shows no SBIN.' }] })
    expect(screen.queryByRole('button', { name: 'Close SBIN' })).toBeNull()
    await userEvent.click(button('No, I do not hold SBIN'))
    await waitFor(() => expect(api.answer).toHaveBeenCalledWith(9, false))
  })

  it('offers nothing for a trade that is closing', async () => {
    await open({ open: [{ ...trade, closing: true }] })
    expect(screen.getByRole('cell', { name: /^Closing/ })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Close SBIN' })).toBeNull()
  })

  it('says when an option follows the levels of its index', async () => {
    await open(
      { open: [{ ...trade, symbol: 'NIFTY24DEC2625000CE', judged_on: 'NIFTY' }] },
      'option'
    )
    expect(screen.getByText('Stop loss and target are NIFTY levels')).toBeInTheDocument()
    expect(api.desk).toHaveBeenCalledWith(['option'])
    await userEvent.click(button('Settings'))
    expect(screen.queryByRole('heading', { name: 'Own values for one stock' })).toBeNull()
  })

  it('saves what holds for every strategy', async () => {
    api.saveSettings.mockResolvedValue(undefined)
    await openPanel('Settings')
    expect(button('Save settings')).toBeDisabled()
    fireEvent.change(screen.getByLabelText('Loss for all strategies in rupees'), {
      target: { value: '1000' },
    })
    await userEvent.click(button('Save settings'))
    await waitFor(() =>
      expect(api.saveSettings).toHaveBeenCalledWith({ ...base.settings, total_loss: 1000 })
    )
  })

  it('saves what a strategy must show in Sandbox before Live', async () => {
    api.saveSettings.mockResolvedValue(undefined)
    await openPanel('Settings')
    const days = screen.getByLabelText('Sandbox days needed before Live')
    fireEvent.change(days, { target: { value: '0' } })
    await userEvent.click(button('Save settings'))
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith('Enter 1 to 250 Sandbox days before Live.')
    )
    expect(api.saveSettings).not.toHaveBeenCalled()
    fireEvent.change(days, { target: { value: '20' } })
    await userEvent.click(
      screen.getByRole('switch', {
        name: 'Start Live only after a profit in Sandbox, after charges',
      })
    )
    await userEvent.click(button('Save settings'))
    await waitFor(() =>
      expect(api.saveSettings).toHaveBeenCalledWith({
        ...base.settings,
        live_days: 20,
        live_profit: false,
      })
    )
  })

  it("saves and removes one stock's own values", async () => {
    api.saveStock.mockResolvedValue(undefined)
    await openPanel('Settings', {
      overrides: [{ symbol: 'INFY', stop_pct: 2, target_pct: null, quantity: 10 }],
    })
    expect(screen.getByText('stop loss 2%, 10 shares')).toBeInTheDocument()
    await userEvent.click(button('Remove INFY'))
    const none = { stop_pct: null, target_pct: null, quantity: null }
    await waitFor(() => expect(api.saveStock).toHaveBeenCalledWith({ symbol: 'INFY', ...none }))
    fireEvent.change(screen.getByLabelText('Stock'), { target: { value: 'SBIN' } })
    fireEvent.change(screen.getByLabelText('Stop loss (%)'), { target: { value: '1.5' } })
    await userEvent.click(button('Save for today'))
    await waitFor(() =>
      expect(api.saveStock).toHaveBeenCalledWith({ symbol: 'SBIN', ...none, stop_pct: 1.5 })
    )
  })

  it('shows what the morning review says and what it could not read', async () => {
    api.review.mockResolvedValue({
      at: '2026-12-24T09:20:00+05:30',
      unread: ['live'],
      rows: [
        {
          mode: 'sandbox',
          symbol: 'SBIN',
          exchange: 'NSE',
          product: 'CNC',
          quantity: 10,
          average: 100,
          price: 95,
          advice: 'exit',
          reason: 'The daily Supertrend is against it.',
          trade_id: null,
        },
      ],
    })
    await open()
    const table = await screen.findByRole('table', { name: 'Morning review' })
    expect(within(table).getByText('Exit')).toBeInTheDocument()
    expect(screen.getByText(/Positions in Live could not be read/)).toBeInTheDocument()
  })

  it('shows what each past day made, and its trades with when they closed', async () => {
    const past: DeskDay = { date: '', mode: 'sandbox', trades: 1, wins: 1, net: 1234, charges: 20 }
    api.days.mockImplementation(async (_kinds: string[], from: string) => {
      const month = from.slice(0, 7)
      return [
        { ...past, date: `${month}-01` },
        { ...past, date: `${month}-01`, mode: 'live', net: -50, wins: 0 },
      ]
    })
    const closed: DeskTrade = {
      ...trade,
      status: 'closed',
      setup: 'Opening range',
      exit_price: 112.5,
      exit_reason: 'target',
      money: 1234,
      closed_at: '2026-12-01T11:05:00+05:30',
    }
    api.day.mockResolvedValue([closed, { ...closed, id: 10, mode: 'live', symbol: 'TCS' }])
    await open()
    expect(api.days).not.toHaveBeenCalled()
    await userEvent.click(button('Past days'))
    await userEvent.click(await screen.findByRole('button', { name: /^1 .*profit of ₹1,234/ }))
    const row = await screen.findByRole('row', { name: /SBIN/ })
    expect(row).toHaveTextContent('112.50')
    expect(row).toHaveTextContent('1,234.00')
    expect(row).toHaveTextContent('Target, 1 Dec, 11:05 am')
    // The Live trade of that day belongs to the Live calendar.
    expect(screen.queryByRole('row', { name: /TCS/ })).toBeNull()
    await userEvent.click(screen.getByRole('radio', { name: 'Live' }))
    expect(await screen.findByRole('button', { name: /^1 .*loss of ₹50/ })).toBeVisible()
  })

  it('lists the strategies that are not running and starts the one that is pressed', async () => {
    await open({
      runs: [run],
      setups: [
        { id: 1, name: 'Opening range', kind: 'stock' },
        { id: 2, name: 'Averages', kind: 'stock' },
        { id: 3, name: 'Daily averages', kind: 'swing' },
      ],
    })
    const idle = within(screen.getByRole('table', { name: 'Not running' }))
    expect(idle.getAllByRole('button').map((each) => each.getAttribute('aria-label'))).toEqual([
      'Start Averages',
      'Start Daily averages',
    ])
    await userEvent.click(button('Start Daily averages'))
    expect(await screen.findByLabelText('Strategy')).toHaveValue('3')
  })

  it('does not list strategies as not running when all of them run', async () => {
    await open({ runs: [run], setups: [{ id: 1, name: 'Opening range', kind: 'stock' }] })
    expect(screen.queryByRole('table', { name: 'Not running' })).toBeNull()
  })

  it('leaves out what was said about watching a trade that is now closed', async () => {
    const note = 'There is no live price for SBIN'
    const closed = { ...trade, exit_price: 99, closed_at: '2026-12-24T11:00:00+05:30' }
    await open({
      closed: [
        { ...closed, note, status: 'closed' },
        { ...closed, id: 10, symbol: 'TCS', note: 'It was not filled.', status: 'missed' },
      ],
    })
    expect(screen.getByRole('row', { name: /TCS/ })).toHaveTextContent('It was not filled.')
    expect(screen.queryByText(note)).toBeNull()
  })

  it('opens the start panel with the strategy a link names', async () => {
    api.desk.mockResolvedValue(base)
    renderWithQuery(<RunStrategies section="stock" />, { route: '/stock-trading/run?start=2' })
    expect(await screen.findByLabelText('Strategy')).toHaveValue('2')
  })
})
