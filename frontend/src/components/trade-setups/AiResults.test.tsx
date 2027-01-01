import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { AiResults as Answers } from '@/api/trade-desk'
import { renderWithQuery } from '@/test/queryRender'
import { screen, userEvent, waitFor } from '@/test/test-utils'
import { AiResults, EarlierRounds } from './AiResults'

const api = vi.hoisted(() => ({ opinions: vi.fn(), fresh: vi.fn() }))
vi.mock('@/api/trade-desk', async (original) => ({
  ...(await original<typeof import('@/api/trade-desk')>()),
  tradeDeskApi: api,
}))

const none = { trades: 0, wins: 0, net: 0 }
const empty: Answers = {
  checked: none,
  unchecked: none,
  refused: { ...none, count: 0 },
  unanswered: 0,
  newest: [],
}
const answers: Answers = {
  checked: { trades: 4, wins: 3, net: 900 },
  unchecked: { trades: 5, wins: 1, net: -700 },
  refused: { count: 3, trades: 2, wins: 0, net: -400 },
  unanswered: 1,
  newest: [
    {
      id: 7,
      at: '2026-12-24T10:05:00+05:30',
      symbol: 'SBIN',
      action: 'BUY',
      answer: 'skip',
      reason: 'The market is falling.',
      by: 'gemini',
      would_have_made: -250,
    },
  ],
}

beforeEach(() => vi.clearAllMocks())

describe('AiResults', () => {
  it('compares trades with and without the AI, and what it refused', async () => {
    api.opinions.mockResolvedValue(answers)
    renderWithQuery(<AiResults setupId={3} />)
    const band = await screen.findByRole('region', { name: 'The AI check' })
    expect(band).toHaveTextContent('Trades the AI checked₹900')
    expect(band).toHaveTextContent('Trades without it-₹700')
    expect(band).toHaveTextContent('3 refused, 1 not worked out')
    expect(screen.getByText('1 trade was not opened because no AI answered.')).toBeVisible()
    expect(screen.getByRole('row', { name: /Buy SBIN/ })).toHaveTextContent(
      /Refused.*The market is falling.*-₹250/
    )
    await userEvent.click(screen.getByRole('radio', { name: 'Live' }))
    await waitFor(() => expect(api.opinions).toHaveBeenLastCalledWith(3, 'live'))
  })

  it('shows nothing until the AI was asked once', async () => {
    api.opinions.mockResolvedValue(empty)
    renderWithQuery(<AiResults setupId={3} />)
    await waitFor(() => expect(api.opinions).toHaveBeenCalled())
    expect(screen.queryByText('What the AI check did')).toBeNull()
  })

  it('says when the answers could not be loaded', async () => {
    api.opinions.mockRejectedValue(new Error('Your session has expired. Please log in again.'))
    renderWithQuery(<AiResults setupId={3} />)
    expect(await screen.findByText(/session has expired/)).toBeVisible()
  })
})

describe('EarlierRounds', () => {
  it("lists this strategy's result in each round", async () => {
    const made = { trades: 4, wins: 1, net: -300, charges: 80, kind: 'stock' }
    api.fresh.mockResolvedValue({
      rounds: [
        {
          number: 1,
          ended_at: '2026-12-29T16:00:00+05:30',
          strategies: [
            { ...made, setup_id: 3, name: 'Mine' },
            { ...made, setup_id: 4, name: 'Other', net: 999 },
          ],
        },
      ],
    })
    renderWithQuery(<EarlierRounds setupId={3} />)
    const row = await screen.findByText(/Round 1, until/)
    expect(row).toHaveTextContent('-₹300, 1 of 4 won')
    expect(screen.queryByText(/999/)).toBeNull()
  })
})
