import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { DayStock, FilterRule, StockDay, StockTradingState } from '@/api/stock-trading'
import type { TestedDay } from '@/api/trade-setups'
import { installBlobText } from '@/test/axiosAnswer'
import { renderWithQuery } from '@/test/queryRender'
import { refusal } from '@/test/refusal'
import { savedFiles } from '@/test/savedFiles'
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
  days: vi.fn(),
  day: vi.fn(),
  makeList: vi.fn(),
}))
const desk = vi.hoisted(() => ({ day: vi.fn() }))
const setups = vi.hoisted(() => ({
  setups: vi.fn(),
  tests: vi.fn(),
  testedDay: vi.fn(),
  startTest: vi.fn(),
}))
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))

vi.mock('@/api/stock-trading', async (original) => ({
  ...(await original<typeof import('@/api/stock-trading')>()),
  stockTradingApi: api,
}))
vi.mock('@/api/trade-desk', async (original) => ({
  ...(await original<typeof import('@/api/trade-desk')>()),
  tradeDeskApi: desk,
}))
vi.mock('@/api/trade-setups', async (original) => ({
  ...(await original<typeof import('@/api/trade-setups')>()),
  tradeSetupsApi: setups,
}))
vi.mock('@/utils/toast', () => ({ showToast: toast }))

const limits = { min: 0, max: 1000000, whole: false }
const rules: FilterRule[] = [
  { id: 'price', label: 'Price', fields: { max: limits, min: limits } },
  { id: 'gap', label: 'Gap at open', fields: { min_pct: limits } },
]

const stock: DayStock = {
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
  removed_at: null,
  day_close: null,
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
      recheck_minutes: 60,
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
    last_trading_day: '2026-12-23',
    running: null,
    company_file: null,
    ...changes,
  }
}

const list: NonNullable<StockDay['list']> = {
  trade_date: '2026-12-24',
  scanned_at: '2026-12-24T09:30:40+05:30',
  checked_at: '2026-12-24T09:45:10+05:30',
  attempted_at: '2026-12-24T09:45:10+05:30',
  problem: null,
  checked: 1300,
  not_checked: 2,
  made_later: false,
  stocks: [stock],
}

const tested: TestedDay = {
  test_id: 3,
  setup: 'Opening range',
  trades: [
    {
      symbol: 'XYZ',
      side: 'buy',
      entry_time: 1_797_998_400,
      entry_price: 100,
      why: 'the price broke out',
      quantity: 10,
      stop: 99,
      target: null,
      exits: [{ time: 1_797_998_700, price: 98, quantity: 10, reason: 'stop' }],
      gross: -20,
      charges: 5,
      net: -25,
    },
  ],
}

const button = (name: string) => screen.getByRole('button', { name })
/** Open Configure, and give back its first number. */
const lowest = async () => {
  await userEvent.click(await screen.findByRole('button', { name: 'Configure' }))
  return screen.findByRole('spinbutton', { name: 'Lowest price' })
}

describe('StockTrading', () => {
  beforeEach(() => {
    window.history.replaceState(null, '', '/stock-trading')
    installBlobText()
    api.state.mockResolvedValue(state())
    api.save.mockResolvedValue(undefined)
    api.day.mockImplementation(async (_kind: string, date: string) => ({
      date,
      list: null,
      making: null,
    }))
    api.days.mockResolvedValue([])
    desk.day.mockResolvedValue([])
    setups.testedDay.mockResolvedValue([])
    setups.tests.mockResolvedValue({ tests: [], most_setups: 4 })
    setups.setups.mockResolvedValue({ setups: [{ id: 1 }, { id: 2 }], settings: null })
  })
  afterEach(() => vi.clearAllMocks())

  it('saves the numbers typed, with the daily switch as it was', async () => {
    renderWithQuery(<StockTrading kind="stock" />)
    const field = await lowest()
    expect(button('Save filters')).toBeDisabled()

    fireEvent.change(field, { target: { value: '75' } })
    await userEvent.click(button('Save filters'))

    await waitFor(() => expect(api.save).toHaveBeenCalledTimes(1))
    const [kind, config, enabled] = api.save.mock.calls[0]
    expect(kind).toBe('stock')
    expect(config.filters.price).toEqual({ on: true, min: 75, max: 5000 })
    expect(config.recheck_minutes).toBe(60)
    expect(enabled).toBe(false)
  })

  it('refuses an empty number instead of sending a zero', async () => {
    renderWithQuery(<StockTrading kind="stock" />)
    fireEvent.change(await lowest(), { target: { value: '' } })
    await userEvent.click(button('Save filters'))

    expect(screen.getByRole('alert')).toHaveTextContent('Enter a number here.')
    expect(screen.getByText('Price: Enter a number here.')).toBeVisible()
    expect(screen.getByRole('spinbutton', { name: 'Lowest price' })).toHaveFocus()
    expect(api.save).not.toHaveBeenCalled()
  })

  it("shows the server's reason beside the filter it is about, until it is changed", async () => {
    api.save.mockRejectedValueOnce(
      refusal('The lowest price is above the highest price.', 'price.min')
    )
    renderWithQuery(<StockTrading kind="stock" />)
    const field = await lowest()
    fireEvent.change(field, { target: { value: '9000' } })
    await userEvent.click(button('Save filters'))
    const said = await screen.findByRole('alert')
    expect(said).toHaveTextContent('The lowest price is above the highest price.')
    expect(said.parentElement).toContainElement(field)
    fireEvent.change(field, { target: { value: '90' } })
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('keeps a filter that is off out of the way, with its saved numbers', async () => {
    renderWithQuery(<StockTrading kind="stock" />)
    await lowest()
    expect(screen.queryByRole('switch', { name: 'Gap at open' })).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: /^More filters ?1, all off$/ }))
    const gap = screen.getByRole('switch', { name: 'Gap at open' })
    expect(screen.queryByLabelText('Gap at open')).toBe(gap)
    await userEvent.click(gap)
    fireEvent.change(screen.getByRole('spinbutton', { name: 'Gap at open' }), {
      target: { value: '' },
    })
    await userEvent.click(screen.getByRole('switch', { name: 'Gap at open' }))
    fireEvent.change(screen.getByRole('spinbutton', { name: 'Lowest price' }), {
      target: { value: '75' },
    })
    await userEvent.click(button('Save filters'))
    await waitFor(() => expect(api.save).toHaveBeenCalled())
    expect(api.save.mock.calls[0][1].filters.gap).toEqual({ on: false, min_pct: 2 })
  })

  it('sorts the stocks from the menu and from a heading', async () => {
    const others = [
      { ...stock, id: 8, symbol: 'ZED', side: 'buy' as const, price: 500 },
      { ...stock, id: 9, symbol: 'MID', price: 200 },
    ]
    api.day.mockResolvedValue({
      date: '2026-12-24',
      list: { ...list, stocks: [others[0], stock, others[1]] },
      making: null,
    })
    renderWithQuery(<StockTrading kind="stock" />)
    const table = await screen.findByRole('table', { name: 'Stocks' })
    const shown = () =>
      within(table)
        .getAllByRole('row')
        .slice(1)
        .map((row) => row.textContent?.slice(0, 3))
    expect(shown()).toEqual(['ZED', 'ABC', 'MID'])
    fireEvent.change(screen.getByLabelText('Sort by'), { target: { value: 'name' } })
    expect(shown()).toEqual(['ABC', 'MID', 'ZED'])
    await userEvent.click(button('Turn the order round'))
    expect(shown()).toEqual(['ZED', 'MID', 'ABC'])
    await userEvent.click(within(table).getByRole('button', { name: 'Price' }))
    expect(shown()).toEqual(['ZED', 'MID', 'ABC'])
    await userEvent.click(within(table).getByRole('button', { name: 'Price' }))
    expect(shown()).toEqual(['ABC', 'MID', 'ZED'])
    expect(within(table).getByRole('columnheader', { name: 'Price' })).toHaveAttribute(
      'aria-sort',
      'ascending'
    )
  })

  it('shows the lowest price before the highest, though the server sorts the names', async () => {
    renderWithQuery(<StockTrading kind="stock" />)
    const first = await lowest()
    const highest = screen.getByRole('spinbutton', { name: 'Highest price' })
    const position = first.compareDocumentPosition(highest)
    expect(position & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('turns the daily scan on', async () => {
    renderWithQuery(<StockTrading kind="stock" />)
    await lowest()
    await userEvent.click(screen.getByRole('switch', { name: 'Run every trading day' }))
    await waitFor(() => expect(api.save).toHaveBeenCalledWith('stock', expect.anything(), true))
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
    renderWithQuery(<StockTrading kind="stock" />)
    expect(await screen.findByText('NSE is not reachable.')).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'Scan now' })).toBeDisabled()
    await userEvent.click(button('Load NSE data'))
    await waitFor(() => expect(api.loadNse).toHaveBeenCalledTimes(1))
    await lowest()
    expect(button('Try on the last trading day')).toBeDisabled()
  })

  it("lists today's stocks with what their volume was compared with, and removes one", async () => {
    api.day.mockResolvedValue({ date: '2026-12-24', list, making: null })
    api.setRemoved.mockResolvedValue(undefined)
    renderWithQuery(<StockTrading kind="stock" />)

    const table = within(await screen.findByRole('table', { name: 'Stocks' }))
    expect(table.getByText('Sell')).toBeInTheDocument()
    expect(table.getByText('-6.00%')).toBeInTheDocument()
    expect(table.getByText('usual by then')).toBeInTheDocument()
    expect(table.getByText('2,000')).toBeInTheDocument()
    expect(screen.getByText(/2 had no price/)).toBeInTheDocument()

    await userEvent.click(table.getByRole('button', { name: 'Remove ABC' }))
    await waitFor(() => expect(api.setRemoved).toHaveBeenCalledWith('stock', 7, true))
  })

  it('shows what the filters on the page would have found, unsaved ones included', async () => {
    api.tryFilters.mockResolvedValue({ trade_date: '2026-12-23', checked: 2400, stocks: [stock] })
    renderWithQuery(<StockTrading kind="stock" />)
    fireEvent.change(await lowest(), { target: { value: '60' } })
    await userEvent.click(button('Try on the last trading day'))

    expect(await screen.findByText(/1 of 2400 stocks passed/)).toBeInTheDocument()
    expect(api.tryFilters.mock.calls[0][1].filters.price.min).toBe(60)
    expect(api.save).not.toHaveBeenCalled()
  })

  it('says why the page could not load', async () => {
    api.state.mockRejectedValue(new Error('Your session has expired. Please log in again.'))
    renderWithQuery(<StockTrading kind="stock" />)
    expect(await screen.findByText(/session has expired/)).toBeInTheDocument()
  })

  it('asks for the delivery figures only while their filter is on', async () => {
    const missing = { ...state().nse, delivery_ready: false }
    api.state.mockResolvedValue(state({ nse: missing }))
    const { unmount } = renderWithQuery(<StockTrading kind="stock" />)
    await lowest()
    expect(screen.queryByRole('button', { name: 'Load NSE data' })).toBeNull()
    unmount()
    const { config } = state()
    config.filters.delivery = { on: true, min_pct: 40 }
    api.state.mockResolvedValue(state({ nse: missing, config }))
    renderWithQuery(<StockTrading kind="stock" />)
    await lowest()
    expect(button('Load NSE data')).toBeEnabled()
  })

  it('uploads a file of company figures and says what it held', async () => {
    api.uploadCompanyFigures.mockResolvedValue({ companies: 2, with_pe: 1 })
    renderWithQuery(<StockTrading kind="stock" />)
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
    api.day.mockResolvedValue({ date: '2026-12-24', list, making: null })
    renderWithQuery(<StockTrading kind="stock" />)
    const details = await screen.findByRole('button', { name: 'Details of ABC' })
    expect(api.details).not.toHaveBeenCalled()
    await userEvent.click(details)
    expect(await screen.findByText('Log in to your broker first.')).toBeInTheDocument()
    expect(screen.getByText('24.5')).toBeInTheDocument()
    expect(api.details).toHaveBeenCalledWith('ABC')
  })

  it('opens on the stocks of the day, with the filters behind Configure', async () => {
    api.day.mockResolvedValue({ date: '2026-12-24', list, making: null })
    renderWithQuery(<StockTrading kind="stock" />)
    expect(await screen.findByRole('table', { name: 'Stocks' })).toBeVisible()
    expect(screen.queryByRole('spinbutton')).toBeNull()
    expect(screen.queryByRole('switch')).toBeNull()
  })

  it('opens on the last trading day when the market is closed', async () => {
    api.state.mockResolvedValue(state({ today: '2026-12-27', trading_day: false }))
    renderWithQuery(<StockTrading kind="stock" />)
    expect(await screen.findByRole('button', { name: /23 Dec, 2026/ })).toBeVisible()
    await waitFor(() => expect(api.day).toHaveBeenCalledWith('stock', '2026-12-23'))
    expect(screen.queryByRole('button', { name: 'Scan now' })).toBeNull()
  })

  it('keeps the stocks an update removed apart, with when, and puts one back', async () => {
    const gone = { ...stock, id: 8, symbol: 'XYZ', name: 'Other', removed: true }
    const at = { ...gone, removed_at: '2026-12-24T10:30:20+05:30' }
    const own = { ...gone, id: 9, symbol: 'OWN' }
    api.day.mockResolvedValue({
      date: '2026-12-24',
      list: { ...list, stocks: [stock, at, own] },
      making: null,
    })
    api.setRemoved.mockResolvedValue(undefined)
    renderWithQuery(<StockTrading kind="stock" />)
    const table = await screen.findByRole('table', { name: 'Stocks' })
    expect(within(table).queryByRole('row', { name: /XYZ/ })).toBeNull()
    await userEvent.click(screen.getByRole('radio', { name: 'Removed 2' }))
    expect(within(table).queryByRole('row', { name: /ABC/ })).toBeNull()
    expect(within(table).getByRole('row', { name: /XYZ/ })).toHaveTextContent('10:30')
    expect(within(table).getByRole('row', { name: /OWN/ })).toHaveTextContent('By you')
    await userEvent.click(within(table).getByRole('button', { name: 'Put back XYZ' }))
    await waitFor(() => expect(api.setRemoved).toHaveBeenCalledWith('stock', 8, false))
  })

  it('shows a past day: its stocks, which were traded, and what each made', async () => {
    const xyz = {
      ...stock,
      id: 8,
      symbol: 'XYZ',
      name: 'XYZ LTD',
      side: 'buy' as const,
      price: 100,
      day_close: 95,
    }
    api.day.mockResolvedValue({
      date: '2026-12-23',
      list: { ...list, trade_date: '2026-12-23', made_later: true, stocks: [stock, xyz] },
      making: null,
    })
    setups.testedDay.mockResolvedValue([tested])
    renderWithQuery(<StockTrading kind="stock" />, { route: '/stock-trading?day=2026-12-23' })
    const band = await screen.findByRole('region', { name: 'The day in short' })
    expect(band).toHaveTextContent('Shortlisted2')
    expect(band).toHaveTextContent('Traded1')
    expect(band).toHaveTextContent('0 of 1 (0%)')
    expect(band).toHaveTextContent('-₹25')
    const stocks = screen.getByRole('table', { name: 'Stocks' })
    expect(within(stocks).getByRole('row', { name: /XYZ/ })).toHaveTextContent('-5.00%')
    // A list of a past day is a record, so nothing on it can be removed.
    expect(within(stocks).queryByRole('button', { name: 'Remove ABC' })).toBeNull()
    await userEvent.click(screen.getByRole('radio', { name: 'Traded 1' }))
    expect(within(stocks).queryByRole('row', { name: /ABC/ })).toBeNull()
    await userEvent.click(screen.getByRole('radio', { name: 'Not traded 1' }))
    expect(within(stocks).queryByRole('row', { name: /XYZ/ })).toBeNull()
    expect(screen.getByRole('table', { name: 'Trades' })).toHaveTextContent('Opening range')
  })

  it('works out the list of a past day, and tests the strategies on it', async () => {
    api.makeList.mockResolvedValue(undefined)
    setups.startTest.mockResolvedValue(4)
    renderWithQuery(<StockTrading kind="stock" />, { route: '/stock-trading?day=2026-12-22' })
    await userEvent.click(await screen.findByRole('button', { name: "Find that day's stocks" }))
    await waitFor(() => expect(api.makeList).toHaveBeenCalledWith('stock', '2026-12-22'))
    const test = button('Test my strategies on this day')
    await waitFor(() => expect(test).toBeEnabled())
    await userEvent.click(test)
    await waitFor(() =>
      expect(setups.startTest).toHaveBeenCalledWith({
        setup_ids: [1, 2],
        days: 1,
        symbols: [],
        worse_pct: 0.05,
        last_day: '2026-12-22',
      })
    )
  })

  it('says when a test cannot take every strategy at once', async () => {
    setups.tests.mockResolvedValue({ tests: [], most_setups: 1 })
    setups.startTest.mockResolvedValue(4)
    renderWithQuery(<StockTrading kind="stock" />, { route: '/stock-trading?day=2026-12-22' })
    await userEvent.click(
      await screen.findByRole('button', { name: 'Test my first 1 strategies on this day' })
    )
    await waitFor(() =>
      expect(setups.startTest).toHaveBeenCalledWith(expect.objectContaining({ setup_ids: [1] }))
    )
  })

  it('goes to the day chosen on the calendar, and only to trading days', async () => {
    api.days.mockResolvedValue([
      { date: '2026-12-22', listed: 7 },
      { date: '2026-12-23', listed: null },
    ])
    renderWithQuery(<StockTrading kind="stock" />)
    await userEvent.click(await screen.findByRole('button', { name: /24 Dec, 2026/ }))
    const day = await screen.findByRole('button', { name: /^22 December 2026/ })
    await waitFor(() => expect(day).toBeEnabled())
    expect(day).toHaveTextContent('7')
    expect(screen.getByRole('button', { name: /^20 December 2026/ })).toBeDisabled()
    await userEvent.click(day)
    await waitFor(() => expect(api.day).toHaveBeenCalledWith('stock', '2026-12-22'))
    expect(window.location.search).toBe('?day=2026-12-22')
  })

  it("saves the day's stocks and trades for Excel", async () => {
    const files = savedFiles()
    api.day.mockResolvedValue({
      date: '2026-12-23',
      list: {
        ...list,
        trade_date: '2026-12-23',
        stocks: [
          stock,
          {
            ...stock,
            id: 8,
            symbol: 'XYZ',
            name: '=XYZ',
            removed: true,
            removed_at: '2026-12-24T10:30:20+05:30',
          },
        ],
      },
      making: null,
    })
    setups.testedDay.mockResolvedValue([tested])
    renderWithQuery(<StockTrading kind="stock" />, { route: '/stock-trading?day=2026-12-23' })
    await userEvent.click(
      await screen.findByRole('button', { name: 'Download the stocks for Excel' })
    )
    await userEvent.click(button('Download the trades for Excel'))
    expect(files.map((file) => file.name)).toEqual([
      'intraday-stocks-2026-12-23.csv',
      'intraday-trades-2026-12-23.csv',
    ])
    const [stocks, trades] = await Promise.all(files.map((file) => file.lines()))
    expect(stocks[1]).toBe('ABC,ABC LTD,Sell,2026-12-24 09:30,94,-6,,150000,120000,2000,,No,,0,')
    // A name a spreadsheet would run is made plain text.
    expect(stocks[2]).toContain("'=XYZ")
    expect(stocks[2]).toMatch(/,Yes,2026-12-24 10:30,1,-25$/)
    expect(trades[1]).toBe(
      'Opening range,Past test,XYZ,Buy,10,2026-12-23 09:30,100,2026-12-23 09:35,98,Stop loss,99,,5,-25,the price broke out'
    )
  })
})

describe('Swing stocks', () => {
  const swing = { ...stock, side: 'buy' as const, trend_pct: 12.5 }
  beforeEach(() => {
    installBlobText()
    const { config } = state()
    config.filters.trend = { on: true, days: 50, min_pct: 10 }
    api.state.mockResolvedValue(
      state({
        config,
        filters: [
          ...rules,
          { id: 'trend', label: 'Trend', fields: { days: limits, min_pct: limits } },
        ],
      })
    )
    api.save.mockResolvedValue(undefined)
    api.day.mockResolvedValue({
      date: '2026-12-24',
      list: { ...list, stocks: [swing] },
      making: null,
    })
    api.days.mockResolvedValue([])
    desk.day.mockResolvedValue([])
    setups.testedDay.mockResolvedValue([])
    setups.tests.mockResolvedValue({ tests: [], most_setups: 4 })
  })
  afterEach(() => vi.clearAllMocks())

  it('lists its own stocks with their trend, and asks only for its own list', async () => {
    renderWithQuery(<StockTrading kind="swing" />, { route: '/stock-trading/swing' })
    const table = within(await screen.findByRole('table', { name: 'Stocks' }))
    expect(table.getByRole('columnheader', { name: /Trend/ })).toBeVisible()
    expect(table.getByText('+12.50%')).toBeVisible()
    expect(screen.getByRole('heading', { name: 'Swing stocks' })).toBeVisible()
    for (const call of [api.state, api.day]) {
      expect(new Set(call.mock.calls.map(([kind]) => kind))).toEqual(new Set(['swing']))
    }
    expect(desk.day).toHaveBeenCalledWith(['swing'], '2026-12-24')
  })

  it('saves its own filters, without the times and the side of the intraday list', async () => {
    renderWithQuery(<StockTrading kind="swing" />, { route: '/stock-trading/swing' })
    const field = await lowest()
    expect(screen.queryByText('Scan time')).toBeNull()
    expect(screen.queryByText('Buy and sell')).toBeNull()
    fireEvent.change(field, { target: { value: '80' } })
    await userEvent.click(button('Save filters'))
    await waitFor(() => expect(api.save).toHaveBeenCalledTimes(1))
    const [kind, config] = api.save.mock.calls[0]
    expect([kind, config.filters.price.min, config.filters.trend]).toEqual([
      'swing',
      80,
      { on: true, days: 50, min_pct: 10 },
    ])
  })

  it('says what to do when there is no list, and makes or turns on the list from there', async () => {
    api.day.mockResolvedValue({ date: '2026-12-24', list: null, making: null })
    api.scan.mockResolvedValue(undefined)
    renderWithQuery(<StockTrading kind="swing" />, { route: '/stock-trading/swing' })
    expect(await screen.findByText(/to buy and keep for some days/)).toBeVisible()
    await userEvent.click(button('Run every trading day'))
    await waitFor(() => expect(api.save).toHaveBeenCalledWith('swing', expect.anything(), true))
    await userEvent.click(button('Make the list now'))
    await waitFor(() => expect(api.scan).toHaveBeenCalledWith('swing'))
  })

  it('makes the list when asked', async () => {
    api.scan.mockResolvedValue(undefined)
    renderWithQuery(<StockTrading kind="swing" />, { route: '/stock-trading/swing' })
    await userEvent.click(await screen.findByRole('button', { name: 'Make the list now' }))
    await waitFor(() => expect(api.scan).toHaveBeenCalledWith('swing'))
  })

  it('sends a day without trades to a test over several days', async () => {
    renderWithQuery(<StockTrading kind="swing" />, { route: '/stock-trading/swing?day=2026-12-23' })
    expect(await screen.findByRole('link', { name: 'Open Past Tests' })).toHaveAttribute(
      'href',
      '/stock-trading/past-tests?kind=swing'
    )
  })
})
