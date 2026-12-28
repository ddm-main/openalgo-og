import { useState } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { SetupConfig, SetupCost, SetupKind } from '@/api/trade-setups'
import { savedSetup } from '@/pages/stock-trading/setupFixture'
import { renderWithQuery } from '@/test/queryRender'
import { fireEvent, screen, waitFor } from '@/test/test-utils'
import { SetupCostBand, useSetupCost } from './SetupCost'

const api = vi.hoisted(() => ({ cost: vi.fn() }))
vi.mock('@/api/trade-setups', async (original) => ({
  ...(await original<typeof import('@/api/trade-setups')>()),
  tradeSetupsApi: api,
}))

const fine: SetupCost = {
  refused: null,
  quantity: 40,
  value: 20_000,
  at_risk: 200,
  risk_set: 500,
  held_back: false,
  charges: 55,
  target: 400,
  charges_pct: 13.7,
  large: false,
  assumed_stop_pct: null,
}
const { config } = savedSetup(1, 'First')

interface BandProps {
  kind: SetupKind
  complete?: boolean
  with?: Partial<SetupConfig>
}

function Band({ kind, complete = true, with: changes }: BandProps) {
  const [shown] = useState({ ...config, ...changes })
  return <SetupCostBand trial={useSetupCost(kind, shown, complete)} />
}

beforeEach(() => {
  vi.clearAllMocks()
  api.cost.mockResolvedValue(fine)
})

describe('SetupCostBand', () => {
  it('shows the figures the server worked out and no warning', async () => {
    renderWithQuery(<Band kind="stock" />)
    expect(await screen.findByText('₹20,000')).toBeInTheDocument()
    expect(screen.getByText('₹55')).toBeInTheDocument()
    expect(api.cost).toHaveBeenCalledWith('stock', config, 500, 1)
    expect(screen.queryByText(/Charges take/)).toBeNull()
    expect(screen.getByRole('link', { name: 'Change it' })).toHaveAttribute(
      'href',
      '/sandbox/commissions'
    )
    expect(screen.queryByText(/is at risk/)).toBeNull()
  })

  it('warns about large charges and a trade smaller than the risk set', async () => {
    api.cost.mockResolvedValue({ ...fine, held_back: true, large: true, charges_pct: 31 })
    renderWithQuery(<Band kind="stock" />)
    expect(await screen.findByText(/Charges take 31% of what the target makes/)).toBeInTheDocument()
    expect(screen.getByText(/You set ₹500 .* only about ₹200 is at risk/)).toBeInTheDocument()
  })

  it.each([
    [1499, false],
    [1500, true],
  ])('says when one stop loss of %d ends the day of a 1,500 limit', async (atRisk, said) => {
    api.cost.mockResolvedValue({ ...fine, at_risk: atRisk })
    renderWithQuery(<Band kind="option" />)
    await screen.findByText('₹20,000')
    const words = screen.queryByText(/Loss for the day is ₹1,500\. So one losing trade/)
    expect(words !== null).toBe(said)
  })

  it('reads a loss for the day set as a part of the capital', async () => {
    const limits = { ...config.limits, loss: { by: 'percent', percent: 2, rupees: 9 } }
    const quantity = { ...config.quantity, capital: 50_000 }
    api.cost.mockResolvedValue({ ...fine, at_risk: 1200 })
    renderWithQuery(<Band kind="stock" with={{ limits, quantity }} />)
    expect(await screen.findByText(/Loss for the day is ₹1,000/)).toBeInTheDocument()
  })

  it('says why there would be no trade, with no figures', async () => {
    const refused = 'A share at this price is too costly.'
    api.cost.mockResolvedValue({ ...fine, refused, quantity: 0, value: 0, charges: 0 })
    renderWithQuery(<Band kind="stock" />)
    expect(await screen.findByText(refused)).toBeInTheDocument()
    expect(screen.queryByText('₹0')).toBeNull()
  })

  it('shows what the server refused instead of the last figures', async () => {
    renderWithQuery(<Band kind="stock" />)
    await screen.findByText('₹20,000')
    api.cost.mockRejectedValue(new Error('Fast length must be shorter.'))
    fireEvent.change(screen.getByLabelText('Example price in rupees'), { target: { value: '900' } })
    expect(await screen.findByText('Fast length must be shorter.')).toBeInTheDocument()
    expect(screen.queryByText('₹20,000')).toBeNull()
  })

  it('asks nothing while a number is empty', async () => {
    renderWithQuery(<Band kind="stock" complete={false} />)
    expect(screen.getByText(/Fill in every number/)).toBeInTheDocument()
    expect(api.cost).not.toHaveBeenCalled()
  })

  it('asks for the lot of an option', async () => {
    renderWithQuery(<Band kind="option" />)
    fireEvent.change(screen.getByLabelText('Example lot size'), { target: { value: '30' } })
    await waitFor(() => expect(api.cost).toHaveBeenLastCalledWith('option', config, 150, 30))
  })
})
