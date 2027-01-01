import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { DayStock, FilterRule, StockDay, StockTradingState } from '@/api/stock-trading'
import type { TestedDay } from '@/api/trade-setups'
import { installBlobText } from '@/test/axiosAnswer'
import { renderWithQuery } from '@/test/queryRender'
import { refusal } from '@/test/refusal'
import { savedFiles } from '@/test/savedFiles'
import { fireEvent, screen, userEvent, waitFor, within } from '@/test/test-utils'
import { base, run, trade } from './deskFixture'
import Today from './Today'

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
const desk = vi.hoisted(() => ({
  day: vi.fn(),
  desk: vi.fn(),
  ready: vi.fn(),
  review: vi.fn(),
  saveStock: vi.fn(),
  planOrder: vi.fn(),
  orderOpinion: vi.fn(),
  placeOrder: vi.fn(),
}))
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
const price: FilterRule = {
  id: 'price',
  label: 'Price',
  shared: true,
  fields: { max: limits, min: limits },
}
const rules: StockTradingState['filters'] = {
  stock: [price, { id: 'gap', label: 'Gap at open', shared: false, fields: { min_pct: limits } }],
  swing: [
    price,
    { id: 'trend', label: 'Trend', shared: false, fields: { days: limits, min_pct: limits } },
  ],
}
const times = {
  direction: 'both',
  scan_time: '09:30',
  last_entry_time: '14:30',
  recheck_minutes: 60,
} as const

const stock: DayStock = {
  symbol: 'ABC',
  name: 'ABC LTD',
  side: 'sell',
  price: 94,
  change_pct: -6,
  volume: 150000,
  compared_volume: 120000,
  volume_rule: 'by_time',
  market_cap: 20_000_000_000,
  hold: 'day',
  joined_at: '2026-12-24T09:30:40+05:30',
  removed: false,
  removed_at: null,
  day_close: null,
}

function state(changes: Partial<StockTradingState> = {}): StockTradingState {
  return {
    configs: {
      stock: {
        ...times,
        filters: { price: { on: true, min: 50, max: 5000 }, gap: { on: false, min_pct: 2 } },
      },
      swing: {
        ...times,
        direction: 'buy',
        filters: {
          price: { on: true, min: 50, max: 5000 },
          trend: { on: true, days: 50, min_pct: 10 },
        },
      },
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
  swing_at: '2026-12-24T08:00:10+05:30',
  problems: [],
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
/** Open Settings, and give back its first number. */
const lowest = async () => {
  await userEvent.click(await screen.findByRole('button', { name: 'Settings' }))
  return screen.findByRole('spinbutton', { name: 'Lowest price' })
}

/** Open Settings on where the figures come from. */
const dataPart = async () => {
  await lowest()
  await userEvent.click(screen.getByRole('radio', { name: 'Data' }))
}
/** Show another group of the day's stocks. */
const show = (group: string) =>
  fireEvent.change(screen.getByLabelText('Stocks to show'), { target: { value: group } })

describe('Today', () => {
  beforeEach(() => {
    window.history.replaceState(null, '', '/stock-trading')
    installBlobText()
    api.state.mockResolvedValue(state())
    api.save.mockResolvedValue(undefined)
    api.day.mockImplementation(async (date: string) => ({
      date,
      list: null,
      making: null,
    }))
    api.days.mockResolvedValue([])
    desk.day.mockResolvedValue([])
    desk.desk.mockResolvedValue(base)
    desk.review.mockResolvedValue(null)
    setups.testedDay.mockResolvedValue([])
    setups.tests.mockResolvedValue({ tests: [], most_setups: 4 })
    setups.setups.mockResolvedValue({ setups: [{ id: 1 }, { id: 2 }], settings: null })
  })
  afterEach(() => vi.clearAllMocks())

  it('saves the numbers typed, with the daily switch as it was', async () => {
    renderWithQuery(<Today />)
    const field = await lowest()
    expect(button('Save filters')).toBeDisabled()

    fireEvent.change(field, { target: { value: '75' } })
    await userEvent.click(button('Save filters'))

    await waitFor(() => expect(api.save).toHaveBeenCalledTimes(1))
    const [configs, enabled] = api.save.mock.calls[0]
    // Set once, it counts for both kinds of trade.
    for (const { filters } of [configs.stock, configs.swing]) {
      expect(filters.price).toEqual({ on: true, min: 75, max: 5000 })
    }
    expect(configs.stock.recheck_minutes).toBe(60)
    expect(configs.swing.filters.trend).toEqual({ on: true, days: 50, min_pct: 10 })
    expect(enabled).toBe(false)
  })

  it('refuses an empty number instead of sending a zero', async () => {
    renderWithQuery(<Today />)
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
    renderWithQuery(<Today />)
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
    renderWithQuery(<Today />)
    await lowest()
    expect(screen.queryByRole('switch', { name: 'Gap at open' })).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: /^More for same day ?1, all off$/ }))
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
    expect(api.save.mock.calls[0][0].stock.filters.gap).toEqual({ on: false, min_pct: 2 })
  })

  it('sorts the stocks from the menu and from a heading', async () => {
    const others = [
      { ...stock, symbol: 'ZED', side: 'buy' as const, price: 500 },
      { ...stock, symbol: 'MID', price: 200 },
    ]
    api.day.mockResolvedValue({
      date: '2026-12-24',
      list: { ...list, stocks: [others[0], stock, others[1]] },
      making: null,
    })
    renderWithQuery(<Today />)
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
    renderWithQuery(<Today />)
    const first = await lowest()
    const highest = screen.getByRole('spinbutton', { name: 'Highest price' })
    const position = first.compareDocumentPosition(highest)
    expect(position & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('turns the daily scan on', async () => {
    renderWithQuery(<Today />)
    await lowest()
    await userEvent.click(screen.getByRole('switch', { name: 'Find stocks every trading day' }))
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
    renderWithQuery(<Today />)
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
    renderWithQuery(<Today />)

    const table = within(await screen.findByRole('table', { name: 'Stocks' }))
    expect(table.getByText('Sell')).toBeInTheDocument()
    expect(table.getByText('-6.00%')).toBeInTheDocument()
    expect(table.getByText('usual by then')).toBeInTheDocument()
    expect(table.getByText('2,000')).toBeInTheDocument()
    expect(screen.getByText(/2 had no price/)).toBeInTheDocument()

    await userEvent.click(table.getByRole('button', { name: 'Remove ABC' }))
    await waitFor(() => expect(api.setRemoved).toHaveBeenCalledWith('ABC', true))
  })

  it('shows what the filters on the page would have found, unsaved ones included', async () => {
    api.tryFilters.mockResolvedValue({ trade_date: '2026-12-23', checked: 2400, stocks: [stock] })
    renderWithQuery(<Today />)
    fireEvent.change(await lowest(), { target: { value: '60' } })
    await userEvent.click(button('Try on the last trading day'))

    expect(await screen.findByText(/1 of 2400 stocks passed/)).toBeInTheDocument()
    expect(api.tryFilters.mock.calls[0][0].stock.filters.price.min).toBe(60)
    expect(api.save).not.toHaveBeenCalled()
  })

  it('says why the page could not load', async () => {
    api.state.mockRejectedValue(new Error('Your session has expired. Please log in again.'))
    renderWithQuery(<Today />)
    expect(await screen.findByText(/session has expired/)).toBeInTheDocument()
  })

  it('asks for the delivery figures only while their filter is on', async () => {
    const missing = { ...state().nse, delivery_ready: false }
    api.state.mockResolvedValue(state({ nse: missing }))
    const { unmount } = renderWithQuery(<Today />)
    await dataPart()
    expect(screen.queryByRole('button', { name: 'Load NSE data' })).toBeNull()
    unmount()
    const { configs } = state()
    configs.stock.filters.delivery = { on: true, min_pct: 40 }
    api.state.mockResolvedValue(state({ nse: missing, configs }))
    renderWithQuery(<Today />)
    await dataPart()
    const panel = screen.getByRole('dialog')
    expect(within(panel).getByRole('button', { name: 'Load NSE data' })).toBeEnabled()
  })

  it('uploads a file of company figures and says what it held', async () => {
    api.uploadCompanyFigures.mockResolvedValue({ companies: 2, with_pe: 1 })
    renderWithQuery(<Today />)
    await dataPart()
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
    renderWithQuery(<Today />)
    const details = await screen.findByRole('button', { name: 'Details of ABC' })
    expect(api.details).not.toHaveBeenCalled()
    await userEvent.click(details)
    expect(await screen.findByText('Log in to your broker first.')).toBeInTheDocument()
    expect(screen.getByText('24.5')).toBeInTheDocument()
    expect(api.details).toHaveBeenCalledWith('ABC')
  })

  it('opens on the stocks of the day, with the filters behind Settings', async () => {
    api.day.mockResolvedValue({ date: '2026-12-24', list, making: null })
    renderWithQuery(<Today />)
    expect(await screen.findByRole('table', { name: 'Stocks' })).toBeVisible()
    expect(screen.queryByRole('spinbutton')).toBeNull()
    expect(screen.queryByRole('switch')).toBeNull()
  })

  it('opens on the last trading day when the market is closed', async () => {
    api.state.mockResolvedValue(state({ today: '2026-12-27', trading_day: false }))
    renderWithQuery(<Today />)
    expect(await screen.findByRole('button', { name: /23 Dec, 2026/ })).toBeVisible()
    await waitFor(() => expect(api.day).toHaveBeenCalledWith('2026-12-23'))
    expect(screen.queryByRole('button', { name: 'Scan now' })).toBeNull()
  })

  it('keeps the stocks an update removed apart, with when, and puts one back', async () => {
    const gone = { ...stock, symbol: 'XYZ', name: 'Other', removed: true }
    const at = { ...gone, removed_at: '2026-12-24T10:30:20+05:30' }
    const own = { ...gone, symbol: 'OWN' }
    api.day.mockResolvedValue({
      date: '2026-12-24',
      list: { ...list, stocks: [stock, at, own] },
      making: null,
    })
    api.setRemoved.mockResolvedValue(undefined)
    renderWithQuery(<Today />)
    const table = await screen.findByRole('table', { name: 'Stocks' })
    expect(within(table).queryByRole('row', { name: /XYZ/ })).toBeNull()
    show('removed')
    expect(within(table).queryByRole('row', { name: /ABC/ })).toBeNull()
    expect(within(table).getByRole('row', { name: /XYZ/ })).toHaveTextContent('10:30')
    expect(within(table).getByRole('row', { name: /OWN/ })).toHaveTextContent('By you')
    await userEvent.click(within(table).getByRole('button', { name: 'Put back XYZ' }))
    await waitFor(() => expect(api.setRemoved).toHaveBeenCalledWith('XYZ', false))
  })

  it('shows a past day: its stocks, which were traded, and what each made', async () => {
    const xyz = {
      ...stock,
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
    setups.testedDay.mockImplementation(async (kind: string) => (kind === 'stock' ? [tested] : []))
    renderWithQuery(<Today />, { route: '/stock-trading?day=2026-12-23' })
    const band = await screen.findByRole('region', { name: 'The day in short' })
    expect(band).toHaveTextContent('Stocks listed2')
    expect(band).toHaveTextContent('Traded1')
    expect(band).toHaveTextContent('0 of 1 (0%)')
    expect(band).toHaveTextContent('-₹25')
    const stocks = screen.getByRole('table', { name: 'Stocks' })
    expect(within(stocks).getByRole('row', { name: /XYZ/ })).toHaveTextContent('-5.00%')
    // A list of a past day is a record, so nothing on it can be removed.
    expect(within(stocks).queryByRole('button', { name: 'Remove ABC' })).toBeNull()
    show('traded')
    expect(within(stocks).queryByRole('row', { name: /ABC/ })).toBeNull()
    show('not')
    expect(within(stocks).queryByRole('row', { name: /XYZ/ })).toBeNull()
    expect(screen.getByRole('table', { name: 'Trades' })).toHaveTextContent('Opening range')
  })

  it('works out the list of a past day, and tests the strategies on it', async () => {
    api.makeList.mockResolvedValue(undefined)
    setups.startTest.mockResolvedValue(4)
    renderWithQuery(<Today />, { route: '/stock-trading?day=2026-12-22' })
    await userEvent.click(await screen.findByRole('button', { name: "Find that day's stocks" }))
    await waitFor(() => expect(api.makeList).toHaveBeenCalledWith('2026-12-22'))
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
    renderWithQuery(<Today />, { route: '/stock-trading?day=2026-12-22' })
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
    renderWithQuery(<Today />)
    await userEvent.click(await screen.findByRole('button', { name: /24 Dec, 2026/ }))
    const day = await screen.findByRole('button', { name: /^22 December 2026/ })
    await waitFor(() => expect(day).toBeEnabled())
    expect(day).toHaveTextContent('7')
    expect(screen.getByRole('button', { name: /^20 December 2026/ })).toBeDisabled()
    await userEvent.click(day)
    await waitFor(() => expect(api.day).toHaveBeenCalledWith('2026-12-22'))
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
            symbol: 'XYZ',
            name: '=XYZ',
            removed: true,
            removed_at: '2026-12-24T10:30:20+05:30',
          },
        ],
      },
      making: null,
    })
    setups.testedDay.mockImplementation(async (kind: string) => (kind === 'stock' ? [tested] : []))
    renderWithQuery(<Today />, { route: '/stock-trading?day=2026-12-23' })
    await userEvent.click(
      await screen.findByRole('button', { name: 'Download the stocks for Excel' })
    )
    await userEvent.click(button('Download the trades for Excel'))
    expect(files.map((file) => file.name)).toEqual([
      'stocks-2026-12-23.csv',
      'stock-trades-2026-12-23.csv',
    ])
    const [stocks, trades] = await Promise.all(files.map((file) => file.lines()))
    expect(stocks[1]).toBe(
      'ABC,ABC LTD,Sell,Same day,2026-12-24 09:30,94,,-6,,150000,120000,2000,,No,,0,'
    )
    // A name a spreadsheet would run is made plain text.
    expect(stocks[2]).toContain("'=XYZ")
    expect(stocks[2]).toMatch(/,Yes,2026-12-24 10:30,1,-25$/)
    expect(trades[1]).toBe(
      'Opening range,Past test,XYZ,Buy,10,2026-12-23 09:30,100,2026-12-23 09:35,98,Stop loss,99,,5,-25,the price broke out'
    )
  })

  it('marks what each stock is for, and shows one kind when asked', async () => {
    const both = {
      ...stock,
      symbol: 'BOTH',
      name: 'Other',
      side: 'buy' as const,
      hold: 'both' as const,
    }
    const swing = { ...both, symbol: 'SWG', hold: 'swing' as const, trend_pct: 12.5 }
    api.day.mockResolvedValue({
      date: '2026-12-24',
      list: { ...list, stocks: [stock, both, swing] },
      making: null,
    })
    renderWithQuery(<Today />)
    const table = within(await screen.findByRole('table', { name: 'Stocks' }))
    expect(table.getByRole('row', { name: /ABC/ })).toHaveTextContent('SellSame day')
    expect(table.getByRole('row', { name: /BOTH/ })).toHaveTextContent('BuySame day or swing')
    expect(table.getByRole('row', { name: /SWG/ })).toHaveTextContent('+12.50%')
    await userEvent.click(screen.getByRole('radio', { name: 'Swing 2' }))
    expect(table.queryByRole('row', { name: /ABC/ })).toBeNull()
    expect(table.getByRole('row', { name: /BOTH/ })).toBeVisible()
    await userEvent.click(screen.getByRole('radio', { name: 'Same day 2' }))
    expect(table.queryByRole('row', { name: /SWG/ })).toBeNull()
  })

  it('says what is happening with each stock, and why one was not traded', async () => {
    const names = ['HELD', 'DONE', 'SKIP', 'WAIT', 'SKIPPED', 'SWG']
    const stocks = names.map((symbol) => ({
      ...stock,
      symbol,
      hold: symbol === 'SWG' ? ('swing' as const) : ('day' as const),
    }))
    api.day.mockResolvedValue({ date: '2026-12-24', list: { ...list, stocks }, making: null })
    const why = 'Buy signal in SKIP not traded: Too many trades open'
    desk.desk.mockResolvedValue({
      ...base,
      runs: [run],
      open: [{ ...trade, symbol: 'HELD', signal_symbol: 'HELD' }],
      closed: [
        {
          ...trade,
          id: 10,
          symbol: 'DONE',
          signal_symbol: 'DONE',
          status: 'closed',
          exit_reason: 'target',
          money: 50,
        },
      ],
      events: [{ id: 1, at: '2026-12-24T10:00:00+05:30', tone: 'info', text: why }],
    })
    renderWithQuery(<Today />)
    const table = within(await screen.findByRole('table', { name: 'Stocks' }))
    const row = (symbol: string) =>
      table.getByRole('button', { name: `Details of ${symbol}` }).closest('tr')
    expect(row('HELD')).toHaveTextContent('Bought 100, trade open')
    expect(row('DONE')).toHaveTextContent('Closed: target')
    expect(row('SKIP')).toHaveTextContent(`Waiting for a signal${why}`)
    expect(row('WAIT')).toHaveTextContent('Waiting for a signal')
    // Its name only begins with the other's.
    expect(row('SKIPPED')).not.toHaveTextContent(why)
    expect(row('SWG')).toHaveTextContent('No strategy is running for it')
    const band = screen.getByRole('region', { name: 'Today in short' })
    expect(band).toHaveTextContent('Open trades1')
    expect(band).toHaveTextContent('1 of 1 (100%)')
    expect(band).toHaveTextContent('Sandbox profit₹149')
    expect(band).not.toHaveTextContent('Live profit')
  })

  it("keeps a stopped strategy's trades in the day's profit, Live apart from Sandbox", async () => {
    const closed = { ...trade, status: 'closed' as const, exit_reason: 'stop' }
    desk.desk.mockResolvedValue({
      ...base,
      runs: [],
      closed: [
        { ...closed, id: 10, money: -300 },
        { ...closed, id: 11, mode: 'live' as const, money: 40 },
      ],
    })
    renderWithQuery(<Today />)
    const band = await screen.findByRole('region', { name: 'Today in short' })
    expect(band).toHaveTextContent('Sandbox profit-₹300')
    expect(band).toHaveTextContent('Live profit₹40')
  })

  it('names what keeps a strategy from trading, and nothing when all is well', async () => {
    desk.desk.mockResolvedValue({ ...base, runs: [run] })
    const { unmount } = renderWithQuery(<Today />)
    await screen.findByRole('region', { name: 'Today in short' })
    expect(screen.queryByRole('alert')).toBeNull()
    unmount()
    const note = 'Not trading: Log in to your broker first.'
    desk.desk.mockResolvedValue({
      ...base,
      runs: [
        { ...run, blocked: true, note },
        { ...run, id: 6, name: 'Averages', ended: 'stops' },
      ],
      events: [
        { id: 3, at: run.started_at, tone: 'problem', text: 'Your computer was asleep.' },
        { id: 2, at: run.started_at, tone: 'info', text: 'Started.' },
      ],
    })
    renderWithQuery(<Today />)
    await screen.findByRole('region', { name: 'Today in short' })
    expect(screen.getAllByRole('alert').map((each) => each.textContent)).toEqual([
      `Opening range: ${note}`,
      'Averages opens no more trades today. Its limit was reached: Stop losses hit.',
      'Your computer was asleep.',
    ])
  })

  it('stops warning about a trade once it is closed', async () => {
    const text = 'There is no live price for SBIN, so its stop loss cannot be watched.'
    const events = [{ id: 1, at: run.started_at, tone: 'problem', text }]
    desk.desk.mockResolvedValue({ ...base, runs: [run], open: [trade], events })
    const { unmount } = renderWithQuery(<Today />)
    expect(await screen.findByRole('alert')).toHaveTextContent(text)
    unmount()
    desk.desk.mockResolvedValue({
      ...base,
      runs: [run],
      closed: [{ ...trade, status: 'closed' }],
      events,
    })
    renderWithQuery(<Today />)
    await screen.findByRole('region', { name: 'Today in short' })
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('says that no signal came once the market has closed', async () => {
    api.day.mockResolvedValue({ date: '2026-12-24', list, making: null })
    desk.desk.mockResolvedValue({ ...base, runs: [run], over: true })
    renderWithQuery(<Today />)
    const table = within(await screen.findByRole('table', { name: 'Stocks' }))
    expect(table.getAllByText('No signal today')).toHaveLength(1)
    expect(table.queryByText('Waiting for a signal')).toBeNull()
  })

  describe('trading a stock by hand', () => {
    const plan = {
      refused: null,
      price: 94,
      quantity: 53,
      amount: 4982,
      stop: 94.94,
      stop_pct: 1,
      target: 92.12,
      target_pct: 2,
      risk: 49.82,
    }
    const live = { ...run, id: 6, setup_id: 2, name: 'Second', mode: 'live' as const }

    async function openOrder(runs = [live, run], settings = base.settings) {
      api.day.mockResolvedValue({ date: '2026-12-24', list, making: null })
      desk.desk.mockResolvedValue({ ...base, runs, settings })
      renderWithQuery(<Today />)
      await userEvent.click(await screen.findByRole('button', { name: 'Trade ABC' }))
      return within(await screen.findByRole('dialog', { name: 'Trade ABC' }))
    }

    it('sends the numbers that were confirmed, to Sandbox first', async () => {
      desk.planOrder.mockResolvedValue(plan)
      desk.placeOrder.mockResolvedValue(undefined)
      const panel = await openOrder()
      await waitFor(() =>
        expect(panel.getByLabelText('Shares')).toHaveAttribute('placeholder', '53')
      )
      // The list has it for a sell, and practice money is offered before real money.
      expect(desk.planOrder).toHaveBeenLastCalledWith({
        run_id: run.id,
        symbol: 'ABC',
        side: 'sell',
        stop_pct: null,
        target_pct: null,
        quantity: null,
      })
      await userEvent.click(panel.getByRole('button', { name: 'Sell in Sandbox' }))
      expect(desk.placeOrder).not.toHaveBeenCalled()
      const question = await screen.findByRole('dialog', { name: 'Sell 53 ABC in Sandbox?' })
      await userEvent.click(within(question).getByRole('button', { name: 'Sell in Sandbox' }))
      await waitFor(() =>
        expect(desk.placeOrder).toHaveBeenCalledExactlyOnceWith({
          run_id: run.id,
          symbol: 'ABC',
          side: 'sell',
          stop_pct: 1,
          target_pct: 2,
          quantity: 53,
        })
      )
    })

    async function confirmWithAI(answers: object[]) {
      desk.planOrder.mockResolvedValue(plan)
      for (const answer of answers) desk.orderOpinion.mockResolvedValueOnce(answer)
      const panel = await openOrder([run], { ...base.settings, ai_check: true })
      await waitFor(() =>
        expect(panel.getByRole('button', { name: 'Sell in Sandbox' })).toBeEnabled()
      )
      await userEvent.click(panel.getByRole('button', { name: 'Sell in Sandbox' }))
      return within(await screen.findByRole('dialog', { name: 'Sell 53 ABC in Sandbox?' }))
    }

    it('shows what the AI check says, and leaves the decision to the trader', async () => {
      desk.placeOrder.mockResolvedValue(undefined)
      const said = { state: 'answered', answer: 'skip', reason: 'It is late.', by: 'Gemini' }
      const question = await confirmWithAI([said])
      expect(
        await question.findByText('The AI check is against this trade: It is late. (Gemini)')
      ).toBeVisible()
      expect(desk.orderOpinion).toHaveBeenCalledWith(
        expect.objectContaining({ symbol: 'ABC', side: 'sell', quantity: 53, stop_pct: 1 })
      )
      await userEvent.click(question.getByRole('button', { name: 'Sell in Sandbox' }))
      await waitFor(() => expect(desk.placeOrder).toHaveBeenCalledOnce())
    })

    it('says so when no AI answered', async () => {
      const question = await confirmWithAI([{ state: 'none' }])
      expect(await question.findByText(/^No AI answered the check/)).toBeVisible()
    })

    it('does not ask the AI while the check is off', async () => {
      desk.planOrder.mockResolvedValue(plan)
      const panel = await openOrder([run])
      await waitFor(() =>
        expect(panel.getByRole('button', { name: 'Sell in Sandbox' })).toBeEnabled()
      )
      await userEvent.click(panel.getByRole('button', { name: 'Sell in Sandbox' }))
      await screen.findByRole('dialog', { name: 'Sell 53 ABC in Sandbox?' })
      expect(desk.orderOpinion).not.toHaveBeenCalled()
    })

    it('says that Live is real money', async () => {
      desk.planOrder.mockResolvedValue(plan)
      const panel = await openOrder()
      await userEvent.selectOptions(panel.getByLabelText('Managed by'), 'Second, Live')
      await waitFor(() => expect(panel.getByRole('button', { name: 'Sell in Live' })).toBeEnabled())
      await userEvent.click(panel.getByRole('button', { name: 'Sell in Live' }))
      expect(
        await screen.findByRole('dialog', { name: 'Sell 53 ABC with real money?' })
      ).toHaveTextContent('A real order goes to your broker.')
    })

    it('says why it would be refused, and sends nothing', async () => {
      desk.planOrder.mockResolvedValue({ refused: 'It is outside your times for new trades.' })
      const panel = await openOrder()
      expect(await panel.findByText('It is outside your times for new trades.')).toBeVisible()
      expect(panel.getByRole('button', { name: 'Sell in Sandbox' })).toBeDisabled()
    })

    it('asks nothing of the server for a number it cannot read', async () => {
      desk.planOrder.mockResolvedValue(plan)
      const panel = await openOrder()
      await waitFor(() =>
        expect(panel.getByRole('button', { name: 'Sell in Sandbox' })).toBeEnabled()
      )
      const asked = desk.planOrder.mock.calls.length
      fireEvent.change(panel.getByLabelText('Shares'), { target: { value: '-5' } })
      expect(panel.getByText('Enter numbers above zero, or leave a field empty.')).toBeVisible()
      expect(panel.getByRole('button', { name: 'Sell in Sandbox' })).toBeDisabled()
      expect(desk.planOrder).toHaveBeenCalledTimes(asked)
    })

    it('waits for the plan of what is typed before it can be sent', async () => {
      desk.planOrder.mockResolvedValue(plan)
      const panel = await openOrder()
      await waitFor(() =>
        expect(panel.getByRole('button', { name: 'Sell in Sandbox' })).toBeEnabled()
      )
      desk.planOrder.mockReturnValue(new Promise(() => {}))
      fireEvent.change(panel.getByLabelText('Shares'), { target: { value: '10' } })
      expect(panel.getByRole('button', { name: 'Sell in Sandbox' })).toBeDisabled()
    })

    it('needs a strategy that is running', async () => {
      const panel = await openOrder([{ ...run, kind: 'swing' }])
      expect(panel.getByText(/Start a strategy for this stock first/)).toBeVisible()
      expect(desk.planOrder).not.toHaveBeenCalled()
    })

    it('is not offered once the market has closed', async () => {
      api.day.mockResolvedValue({ date: '2026-12-24', list, making: null })
      desk.desk.mockResolvedValue({ ...base, over: true, runs: [run] })
      renderWithQuery(<Today />)
      expect(await screen.findByRole('button', { name: 'Remove ABC' })).toBeVisible()
      expect(screen.queryByRole('button', { name: 'Trade ABC' })).toBeNull()
    })

    it('says that the order is on its way', async () => {
      api.day.mockResolvedValue({ date: '2026-12-24', list, making: null })
      desk.desk.mockResolvedValue({ ...base, runs: [run], ordered: ['ABC'] })
      renderWithQuery(<Today />)
      expect(await screen.findByText('Your order is being placed')).toBeVisible()
    })
  })

  it("saves and removes one stock's own values", async () => {
    desk.saveStock.mockResolvedValue(undefined)
    desk.desk.mockResolvedValue({
      ...base,
      overrides: [{ symbol: 'INFY', stop_pct: 2, target_pct: null, quantity: 10 }],
    })
    renderWithQuery(<Today />)
    await userEvent.click(await screen.findByRole('button', { name: 'Settings' }))
    await userEvent.click(screen.getByRole('radio', { name: 'Money and limits' }))
    expect(await screen.findByText('stop loss 2%, 10 shares')).toBeInTheDocument()
    await userEvent.click(button('Remove INFY'))
    const none = { stop_pct: null, target_pct: null, quantity: null }
    await waitFor(() => expect(desk.saveStock).toHaveBeenCalledWith({ symbol: 'INFY', ...none }))
    fireEvent.change(screen.getByLabelText('Stock'), { target: { value: 'SBIN' } })
    fireEvent.change(screen.getByLabelText('Stop loss (%)'), { target: { value: '1.5' } })
    await userEvent.click(button('Save for today'))
    await waitFor(() =>
      expect(desk.saveStock).toHaveBeenCalledWith({ symbol: 'SBIN', ...none, stop_pct: 1.5 })
    )
  })

  it('keeps what happened closed until it is asked for', async () => {
    desk.desk.mockResolvedValue({
      ...base,
      events: [{ id: 1, at: run.started_at, tone: 'info', text: 'Bought 5 SBIN.' }],
    })
    renderWithQuery(<Today />)
    const more = await screen.findByRole('button', { name: /^What happened/ })
    expect(screen.queryByText('Bought 5 SBIN.')).toBeNull()
    expect(desk.review).not.toHaveBeenCalled()
    await userEvent.click(more)
    expect(screen.getByText('Bought 5 SBIN.')).toBeVisible()
    expect(await screen.findByRole('region', { name: 'Morning review' })).toBeVisible()
  })

  it.each([
    ['today', new Date().toISOString(), true],
    ['an earlier day', '2026-12-01T09:29:00+05:30', false],
  ])('asks for a broker login only for a review of %s', async (_day, at, asks) => {
    desk.review.mockResolvedValue({ at, rows: [], unread: ['live'] })
    renderWithQuery(<Today />)
    await userEvent.click(await screen.findByRole('button', { name: /^What happened/ }))
    expect(await screen.findByText(/^Last done/)).toBeVisible()
    expect(screen.queryByText(/Positions in Live could not/) !== null).toBe(asks)
  })

  it('shows what is still held while the market is closed', async () => {
    api.state.mockResolvedValue(state({ today: '2026-12-27', trading_day: false }))
    desk.desk.mockResolvedValue({ ...base, open: [trade] })
    renderWithQuery(<Today />)
    expect(await screen.findByRole('table', { name: 'Open trades' })).toHaveTextContent('SBIN')
  })
})
