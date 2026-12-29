import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Fresh } from '@/api/trade-desk'
import { renderWithQuery } from '@/test/queryRender'
import { refusal } from '@/test/refusal'
import { screen, userEvent, waitFor } from '@/test/test-utils'
import { StartFresh } from './StartFresh'

const desk = vi.hoisted(() => ({ fresh: vi.fn(), startFresh: vi.fn() }))
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))

vi.mock('@/api/trade-desk', async (original) => ({
  ...(await original<typeof import('@/api/trade-desk')>()),
  tradeDeskApi: desk,
}))
vi.mock('@/utils/toast', () => ({ showToast: toast }))

const fresh: Fresh = {
  trades: 3,
  wins: 1,
  net: -420,
  charges: 90,
  open: 1,
  stock_money: 100000,
  option_money: 100000,
  rounds: [
    {
      number: 1,
      trades: 1,
      wins: 1,
      net: 50,
      charges: 10,
      started_at: '2026-12-21T09:30:00+05:30',
      ended_at: '2026-12-24T16:00:00+05:30',
      strategies: [
        { setup_id: 1, kind: 'stock', name: 'EMA', trades: 1, wins: 1, net: 50, charges: 10 },
      ],
    },
  ],
}

async function open() {
  const user = userEvent.setup()
  renderWithQuery(<StartFresh />)
  await user.click(screen.getByRole('button', { name: 'Start fresh' }))
  return user
}

beforeEach(() => {
  desk.fresh.mockResolvedValue(fresh)
  desk.startFresh.mockResolvedValue(undefined)
})
afterEach(() => vi.clearAllMocks())

describe('Start fresh', () => {
  it('says what is cleared and lists the rounds before', async () => {
    await open()
    expect(await screen.findByText(/3 trades, .*420.* after charges/)).toBeInTheDocument()
    expect(screen.getByText(/1 still open: it ends at the last price/)).toBeInTheDocument()
    expect(screen.getByText(/EMA: 1 trade,/)).toBeInTheDocument()
  })

  it('clears only after the confirmation, with the money typed', async () => {
    const user = await open()
    const stocks = await screen.findByLabelText('Money for stocks')
    await user.clear(stocks)
    await user.type(stocks, '200000')
    await user.click(screen.getByRole('button', { name: 'Start fresh' }))
    expect(desk.startFresh).not.toHaveBeenCalled()
    expect(screen.getByText(/3,00,000/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Clear and start fresh' }))
    await waitFor(() =>
      expect(desk.startFresh).toHaveBeenCalledWith({ stock_money: 200000, option_money: 100000 })
    )
    expect(toast.success).toHaveBeenCalled()
  })

  it('clears nothing when the trader keeps everything', async () => {
    const user = await open()
    await screen.findByLabelText('Money for stocks')
    await user.click(screen.getByRole('button', { name: 'Start fresh' }))
    await user.click(screen.getByRole('button', { name: 'Keep everything' }))
    expect(desk.startFresh).not.toHaveBeenCalled()
  })

  it.each(['', '999', 'abc'])('refuses the money "%s"', async (text) => {
    const user = await open()
    const stocks = await screen.findByLabelText('Money for stocks')
    await user.clear(stocks)
    if (text) await user.type(stocks, text)
    expect(screen.getByRole('button', { name: 'Start fresh' })).toBeDisabled()
    expect(screen.getByText('Enter 1,000 rupees or more for each.')).toBeInTheDocument()
  })

  it("shows the server's reason and stays open when it is refused", async () => {
    desk.startFresh.mockRejectedValue(refusal('OpenAlgo is placing a trade right now.', null))
    const user = await open()
    await screen.findByLabelText('Money for stocks')
    await user.click(screen.getByRole('button', { name: 'Start fresh' }))
    await user.click(screen.getByRole('button', { name: 'Clear and start fresh' }))
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        expect.stringContaining('OpenAlgo is placing a trade right now.')
      )
    )
    expect(screen.getByLabelText('Money for stocks')).toBeInTheDocument()
  })
})
