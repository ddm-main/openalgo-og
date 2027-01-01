import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { DeskTrade } from '@/api/trade-desk'
import { renderWithQuery } from '@/test/queryRender'
import { screen, waitFor, within } from '@/test/test-utils'
import { base, run } from './deskFixture'
import OptionDays from './OptionDays'

const setups = vi.hoisted(() => ({
  today: vi.fn(),
  indexes: vi.fn(),
  testedDay: vi.fn(),
  tests: vi.fn(),
  setups: vi.fn(),
}))
const desk = vi.hoisted(() => ({ day: vi.fn(), ready: vi.fn(), desk: vi.fn() }))
vi.mock('@/api/trade-setups', async (original) => ({
  ...(await original<typeof import('@/api/trade-setups')>()),
  tradeSetupsApi: setups,
}))
vi.mock('@/api/trade-desk', async (original) => ({
  ...(await original<typeof import('@/api/trade-desk')>()),
  tradeDeskApi: desk,
}))

const nifty = { index: 'NIFTY', close: 25_250, previous_close: 25_000, high: 25_300, low: 24_990 }
const trade: DeskTrade = {
  id: 1,
  run_id: 1,
  setup: 'Opening range',
  mode: 'sandbox',
  symbol: 'NIFTY29DEC2625250CE',
  exchange: 'NFO',
  action: 'BUY',
  side: 'buy',
  signal_symbol: 'NIFTY',
  judged_on: 'NIFTY29DEC2625250CE',
  status: 'closed',
  quantity: 75,
  held: 0,
  entry_price: 120,
  last_price: 130,
  exit_price: 130,
  amount: 9000,
  risked: 900,
  why: 'the price broke out',
  added: 0,
  kept: false,
  stop: 108,
  target: 144,
  money: 690,
  charges: 60,
  exit_reason: 'target',
  note: '',
  closing: false,
  opened_at: '2026-12-24T10:00:00+05:30',
  closed_at: '2026-12-24T11:00:00+05:30',
}

beforeEach(() => {
  vi.clearAllMocks()
  setups.today.mockResolvedValue({
    today: '2026-12-24',
    trading_day: true,
    last_trading_day: '2026-12-23',
  })
  setups.indexes.mockResolvedValue({ indexes: [nifty], problem: null })
  setups.testedDay.mockResolvedValue([])
  setups.tests.mockResolvedValue({ tests: [], most_setups: 4 })
  setups.setups.mockResolvedValue({ setups: [{ id: 1 }], settings: null })
  desk.day.mockResolvedValue([])
  desk.desk.mockResolvedValue(base)
  desk.ready.mockResolvedValue({ closed: null, parts: [] })
})

const band = () => screen.findByRole('region', { name: 'Today in short' })

describe('OptionDays', () => {
  it('shows how the index moved, the option chosen and what it made', async () => {
    desk.desk.mockResolvedValue({ ...base, runs: [{ ...run, money: 690 }], closed: [trade] })
    renderWithQuery(<OptionDays />, { route: '/option-trading' })
    await waitFor(async () => expect(await band()).toHaveTextContent('25,250.00'))
    expect(await band()).toHaveTextContent('+1.00%')
    expect(await band()).toHaveTextContent('24,990.00 to 25,300.00')
    expect(await band()).toHaveTextContent('1 of 1 (100%)')
    expect(await band()).toHaveTextContent('₹690')
    const trades = within(screen.getByRole('table', { name: 'Closed today' }))
    expect(trades.getByText(/NIFTY29DEC2625250CE/)).toBeVisible()
    expect(desk.desk).toHaveBeenCalledWith(['option'])
    expect(setups.indexes).toHaveBeenCalledWith('2026-12-24')
  })

  it('says where to start a strategy when none runs', async () => {
    renderWithQuery(<OptionDays />, { route: '/option-trading' })
    expect(await screen.findByRole('link', { name: 'Open Strategies' })).toHaveAttribute(
      'href',
      '/option-trading/strategies'
    )
    expect(screen.queryByText('No option was traded yet today')).toBeNull()
  })

  it('says that nothing was traded yet while a strategy runs', async () => {
    desk.desk.mockResolvedValue({ ...base, runs: [run] })
    renderWithQuery(<OptionDays />, { route: '/option-trading' })
    expect(await screen.findByText('No option was traded yet today')).toBeVisible()
  })

  it('opens on the last trading day when the market is closed', async () => {
    setups.today.mockResolvedValue({
      today: '2026-12-27',
      trading_day: false,
      last_trading_day: '2026-12-24',
    })
    renderWithQuery(<OptionDays />, { route: '/option-trading' })
    expect(await screen.findByRole('button', { name: /24 Dec, 2026/ })).toBeVisible()
    await waitFor(() => expect(setups.indexes).toHaveBeenCalledWith('2026-12-24'))
    expect(
      await screen.findByRole('button', { name: 'Test my strategies on this day' })
    ).toBeVisible()
  })

  it('shows no index price as missing, with the reason', async () => {
    setups.indexes.mockResolvedValue({
      indexes: [{ index: 'NIFTY', close: null, previous_close: null, high: null, low: null }],
      problem: 'Log in to your broker first.',
    })
    renderWithQuery(<OptionDays />, { route: '/option-trading' })
    expect(await screen.findByText('Log in to your broker first.')).toBeVisible()
    expect(await band()).not.toHaveTextContent('0.00')
  })

  it('says why the page could not load', async () => {
    setups.today.mockRejectedValue(new Error('Your session has expired. Please log in again.'))
    renderWithQuery(<OptionDays />, { route: '/option-trading' })
    expect(await screen.findByText(/session has expired/)).toBeVisible()
  })
})
