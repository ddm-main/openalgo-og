import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { FilterRule, StockTradingState, TodaysStock } from '@/api/stock-trading'
import { installBlobText } from '@/test/axiosAnswer'
import { renderWithQuery } from '@/test/queryRender'
import { fireEvent, screen, userEvent, waitFor, within } from '@/test/test-utils'
import StockTrading from './StockTrading'

const api = vi.hoisted(() => ({
  state: vi.fn(),
  save: vi.fn(),
  tryFilters: vi.fn(),
  loadNse: vi.fn(),
  scan: vi.fn(),
  setRemoved: vi.fn(),
  details: vi.fn(),
  uploadCompanyFigures: vi.fn(),
}))
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))

vi.mock('@/api/stock-trading', async (original) => ({
  ...(await original<typeof import('@/api/stock-trading')>()),
  stockTradingApi: api,
}))
vi.mock('@/utils/toast', () => ({ showToast: toast }))

const limits = { min: 0, max: 1000000, whole: false }
const rules: FilterRule[] = [
  { id: 'price', label: 'Price', fields: { max: limits, min: limits } },
  { id: 'gap', label: 'Gap at open', fields: { min_pct: limits } },
]

const stock: TodaysStock = {
  id: 7,
  symbol: 'ABC',
  name: 'ABC LTD',
  side: 'sell',
  price: 94,
  change_pct: -6,
  volume: 150000,
  compared_volume: 120000,
  volume_rule: 'by_time',
  market_cap: 20_000_000_000,
  joined_at: '2026-12-24T09:30:40+05:30',
  removed: false,
}

function state(changes: Partial<StockTradingState> = {}): StockTradingState {
  return {
    config: {
      filters: {
        price: { on: true, min: 50, max: 5000 },
        gap: { on: false, min_pct: 2 },
      } as StockTradingState['config']['filters'],
      direction: 'both',
      scan_time: '09:30',
      last_entry_time: '14:30',
      recheck_minutes: 15,
    },
    enabled: false,
    settings_problem: null,
    filters: rules,
    nse: {
      ready: true,
      delivery_ready: true,
      latest: '2026-12-23',
      expected: '2026-12-23',
      days: 31,
      days_needed: 31,
      problem: null,
    },
    today: '2026-12-24',
    trading_day: true,
    list: null,
    running: null,
    company_file: null,
    ...changes,
  }
}

const button = (name: string) => screen.getByRole('button', { name })
const lowest = () => screen.findByRole('spinbutton', { name: 'Lowest price' })

describe('StockTrading', () => {
  beforeEach(() => {
    installBlobText()
    api.state.mockResolvedValue(state())
    api.save.mockResolvedValue(undefined)
  })
  afterEach(() => vi.clearAllMocks())

  it('saves the numbers typed, with the daily switch as it was', async () => {
    renderWithQuery(<StockTrading />)
    const field = await lowest()
    expect(button('Save filters')).toBeDisabled()

    fireEvent.change(field, { target: { value: '75' } })
    await userEvent.click(button('Save filters'))

    await waitFor(() => expect(api.save).toHaveBeenCalledTimes(1))
    const [config, enabled] = api.save.mock.calls[0]
    expect(config.filters.price).toEqual({ on: true, min: 75, max: 5000 })
    expect(config.recheck_minutes).toBe(15)
    expect(enabled).toBe(false)
  })

  it('refuses an empty number instead of sending a zero', async () => {
    renderWithQuery(<StockTrading />)
    fireEvent.change(await lowest(), { target: { value: '' } })
    await userEvent.click(button('Save filters'))

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith('Fill in every number before saving.')
    )
    expect(api.save).not.toHaveBeenCalled()
  })

  it('shows the lowest price before the highest, though the server sorts the names', async () => {
    renderWithQuery(<StockTrading />)
    const highest = screen.findByRole('spinbutton', { name: 'Highest price' })
    const position = (await lowest()).compareDocumentPosition(await highest)
    expect(position & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('turns the daily scan on', async () => {
    renderWithQuery(<StockTrading />)
    await userEvent.click(await screen.findByRole('switch', { name: 'Run every trading day' }))
    await waitFor(() => expect(api.save).toHaveBeenCalledWith(expect.anything(), true))
  })

  it('offers the download and holds the scan back until NSE data is loaded', async () => {
    api.state.mockResolvedValue(
      state({
        nse: {
          ...state().nse,
          ready: false,
          latest: null,
          days: 3,
          problem: 'NSE is not reachable.',
        },
      })
    )
    api.loadNse.mockResolvedValue(undefined)
    renderWithQuery(<StockTrading />)
    await lowest()

    expect(screen.getByText('NSE is not reachable.')).toBeInTheDocument()
    expect(button('Scan now')).toBeDisabled()
    expect(button('Try on the last trading day')).toBeDisabled()
    await userEvent.click(button('Load NSE data'))
    await waitFor(() => expect(api.loadNse).toHaveBeenCalledTimes(1))
  })

  it("lists today's stocks with what their volume was compared with, and removes one", async () => {
    api.state.mockResolvedValue(
      state({
        list: {
          trade_date: '2026-12-24',
          scanned_at: '2026-12-24T09:30:40+05:30',
          checked_at: '2026-12-24T09:45:10+05:30',
          attempted_at: '2026-12-24T09:45:10+05:30',
          problem: null,
          checked: 1300,
          not_checked: 2,
          stocks: [stock],
        },
      })
    )
    api.setRemoved.mockResolvedValue(undefined)
    renderWithQuery(<StockTrading />)

    const table = within(await screen.findByRole('table', { name: "Today's stocks" }))
    expect(table.getByText('Sell')).toBeInTheDocument()
    expect(table.getByText('-6.00%')).toBeInTheDocument()
    expect(table.getByText('usual by this time')).toBeInTheDocument()
    expect(table.getByText('2,000')).toBeInTheDocument()
    expect(screen.getByText(/2 had no price/)).toBeInTheDocument()

    await userEvent.click(table.getByRole('button', { name: 'Remove ABC' }))
    await waitFor(() => expect(api.setRemoved).toHaveBeenCalledWith(7, true))
  })

  it('shows what the filters on the page would have found, unsaved ones included', async () => {
    api.tryFilters.mockResolvedValue({ trade_date: '2026-12-23', checked: 2400, stocks: [stock] })
    renderWithQuery(<StockTrading />)
    fireEvent.change(await lowest(), { target: { value: '60' } })
    await userEvent.click(button('Try on the last trading day'))

    expect(await screen.findByText(/1 of 2400 stocks passed/)).toBeInTheDocument()
    expect(api.tryFilters.mock.calls[0][0].filters.price.min).toBe(60)
    expect(api.save).not.toHaveBeenCalled()
  })

  it('says why the page could not load', async () => {
    api.state.mockRejectedValue(new Error('Your session has expired. Please log in again.'))
    renderWithQuery(<StockTrading />)
    expect(await screen.findByText(/session has expired/)).toBeInTheDocument()
  })

  it('asks for the delivery figures only while their filter is on', async () => {
    const missing = { ...state().nse, delivery_ready: false }
    api.state.mockResolvedValue(state({ nse: missing }))
    const { unmount } = renderWithQuery(<StockTrading />)
    await lowest()
    expect(screen.queryByRole('button', { name: 'Load NSE data' })).toBeNull()
    unmount()
    const { config } = state()
    config.filters.delivery = { on: true, min_pct: 40 }
    api.state.mockResolvedValue(state({ nse: missing, config }))
    renderWithQuery(<StockTrading />)
    await lowest()
    expect(button('Load NSE data')).toBeEnabled()
  })

  it('uploads a file of company figures and says what it held', async () => {
    api.uploadCompanyFigures.mockResolvedValue({ companies: 2, with_pe: 1 })
    renderWithQuery(<StockTrading />)
    await lowest()
    const file = new File(['Symbol,P/E\nSBIN,9'], 'figures.csv', { type: 'text/csv' })
    await userEvent.upload(screen.getByLabelText('Company figures file'), file)
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith('2 companies saved, 1 with a P/E.')
    )
    expect(api.uploadCompanyFigures).toHaveBeenCalledWith('Symbol,P/E\nSBIN,9')
  })

  it("opens a stock's details, with why the chart is missing", async () => {
    api.details.mockResolvedValue({
      symbol: 'ABC',
      nse: null,
      chart: null,
      chart_problem: 'Log in to your broker first.',
      company: [{ name: 'P/E', value: 24.5 }],
    })
    api.state.mockResolvedValue(
      state({
        list: {
          trade_date: '2026-12-24',
          scanned_at: '2026-12-24T09:30:40+05:30',
          checked_at: '2026-12-24T09:30:40+05:30',
          attempted_at: '2026-12-24T09:30:40+05:30',
          problem: null,
          checked: 10,
          not_checked: 0,
          stocks: [stock],
        },
      })
    )
    renderWithQuery(<StockTrading />)
    await lowest()
    expect(api.details).not.toHaveBeenCalled()
    await userEvent.click(button('Details of ABC'))
    expect(await screen.findByText('Log in to your broker first.')).toBeInTheDocument()
    expect(screen.getByText('24.5')).toBeInTheDocument()
    expect(api.details).toHaveBeenCalledWith('ABC')
  })
})
