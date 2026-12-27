import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { Desk, DeskRun, DeskTrade } from '@/api/trade-desk'
import { renderWithQuery } from '@/test/queryRender'
import { fireEvent, screen, userEvent, waitFor, within } from '@/test/test-utils'
import RunSetups from './RunSetups'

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
  stop: 99,
  target: 102,
  money: 99,
  charges: 1,
  exit_reason: null,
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
    live_on: false,
  },
  overrides: [],
}

const good = { label: 'Broker', ok: true, words: 'Logged in.', needed: true }

beforeEach(() => {
  vi.clearAllMocks()
  api.review.mockResolvedValue(null)
  for (const each of [api.start, api.stop, api.close, api.levels, api.answer]) {
    each.mockResolvedValue(undefined)
  }
})

async function open(changes: Partial<Desk> = {}, section: 'stock' | 'option' = 'stock') {
  api.desk.mockResolvedValue({ ...base, ...changes })
  renderWithQuery(<RunSetups section={section} />)
  await screen.findByRole('heading', { name: 'Start a setup' })
}

const button = (name: string) => screen.getByRole('button', { name })

describe('RunSetups', () => {
  it('starts a setup only after its check passes', async () => {
    api.check.mockResolvedValue({ ready: true, checks: [good] })
    await open()
    expect(button('Start in Sandbox')).toBeDisabled()
    await userEvent.click(button('Check'))
    await waitFor(() => expect(button('Start in Sandbox')).toBeEnabled())
    await userEvent.click(button('Start in Sandbox'))
    await waitFor(() => expect(api.start).toHaveBeenCalledWith(1, 'sandbox'))
  })

  it('keeps Start off and says what is missing', async () => {
    api.check.mockResolvedValue({
      ready: false,
      checks: [
        good,
        { ...good, label: 'Money', ok: false, words: 'Add money first.' },
        { ...good, label: 'Alerts', ok: false, words: 'No alerts set up.', needed: false },
      ],
    })
    await open()
    await userEvent.click(button('Check'))
    const list = await screen.findByRole('list', { name: 'Ready check' })
    const rows = within(list).getAllByRole('listitem')
    expect(rows.map((row) => row.textContent)).toEqual([
      'BrokerReadyLogged in.',
      'MoneyNot readyAdd money first.',
      'AlertsLook at thisNo alerts set up.',
    ])
    expect(button('Start in Sandbox')).toBeDisabled()
  })

  it('asks for a new check when the setup or the mode changes', async () => {
    api.check.mockResolvedValue({ ready: true, checks: [good] })
    await open()
    await userEvent.click(button('Check'))
    await waitFor(() => expect(button('Start in Sandbox')).toBeEnabled())
    await userEvent.click(screen.getByRole('radio', { name: 'Live' }))
    expect(button('Start in Live')).toBeDisabled()
    await userEvent.click(button('Check'))
    await waitFor(() => expect(button('Start in Live')).toBeEnabled())
    fireEvent.change(screen.getByLabelText('Setup'), { target: { value: '2' } })
    expect(button('Start in Live')).toBeDisabled()
  })

  it('starts in Live only after a second yes', async () => {
    api.check.mockResolvedValue({ ready: true, checks: [good] })
    await open()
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

  it('stops a setup only after it is confirmed', async () => {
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
  ])('says what a setup is doing: %o', async (change, words) => {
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
    expect(screen.getByRole('cell', { name: 'Closing' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Close SBIN' })).toBeNull()
  })

  it('says when an option follows the levels of its index', async () => {
    await open(
      { open: [{ ...trade, symbol: 'NIFTY24DEC2625000CE', judged_on: 'NIFTY' }] },
      'option'
    )
    expect(screen.getByText('Stop loss and target are NIFTY levels')).toBeInTheDocument()
    expect(api.desk).toHaveBeenCalledWith(['option'])
    expect(screen.queryByRole('heading', { name: 'Own values for one stock' })).toBeNull()
  })

  it('saves what holds for every setup', async () => {
    api.saveSettings.mockResolvedValue(undefined)
    await open()
    expect(button('Save settings')).toBeDisabled()
    fireEvent.change(screen.getByLabelText('Loss for all setups in rupees'), {
      target: { value: '1000' },
    })
    await userEvent.click(button('Save settings'))
    await waitFor(() =>
      expect(api.saveSettings).toHaveBeenCalledWith({ ...base.settings, total_loss: 1000 })
    )
  })

  it("saves and removes one stock's own values", async () => {
    api.saveStock.mockResolvedValue(undefined)
    await open({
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
})
