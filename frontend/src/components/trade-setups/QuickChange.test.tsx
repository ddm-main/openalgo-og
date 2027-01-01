import { beforeEach, describe, expect, it, vi } from 'vitest'
import { savedSetup, settings } from '@/pages/stock-trading/setupFixture'
import { renderWithQuery } from '@/test/queryRender'
import { fireEvent, screen, userEvent, waitFor } from '@/test/test-utils'
import { QuickChange } from './QuickChange'
import type { Strategy } from './StrategyTable'

const api = vi.hoisted(() => ({ change: vi.fn(), cost: vi.fn() }))
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))
vi.mock('@/api/trade-setups', async (original) => ({
  ...(await original<typeof import('@/api/trade-setups')>()),
  tradeSetupsApi: api,
}))
vi.mock('@/utils/toast', () => ({ showToast: toast }))

const strategies: Strategy[] = ['First', 'Second', 'Third'].map((name, at) => ({
  kind: 'stock',
  setup: savedSetup(at + 1, name),
  settings,
}))

beforeEach(() => {
  vi.clearAllMocks()
  api.change.mockResolvedValue(undefined)
  api.cost.mockResolvedValue({
    refused: null,
    quantity: 40,
    value: 20_000,
    at_risk: 800,
    target: null,
    charges: 45,
  })
})

const button = (name: string) => screen.getByRole('button', { name })
const type = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } })

async function open(unsaved: number[] = []) {
  renderWithQuery(<QuickChange strategies={strategies} unsaved={new Set(unsaved)} />)
  await userEvent.click(button('Quick change'))
}

describe('QuickChange', () => {
  it('changes the chosen strategies only, and shows the loss in rupees before saving', async () => {
    await open()
    expect(button('Save')).toBeDisabled()
    await userEvent.click(screen.getByRole('checkbox', { name: 'First' }))
    await userEvent.click(screen.getByRole('checkbox', { name: 'Third' }))
    expect(button('Save')).toBeDisabled()
    type('Stop loss, %', '4')
    const list = screen.getByRole('list', { name: 'What changes' })
    expect(list).toHaveTextContent('Stop loss, Distance: 1 to 4')
    expect((await screen.findAllByText(/loses about ₹800 at the stop loss/)).length).toBe(2)
    await userEvent.click(button('Save'))
    await waitFor(() => expect(api.change).toHaveBeenCalledTimes(2))
    const expected = savedSetup(1, 'First').config
    Object.assign(expected.exits.stop as object, { value: 4 })
    expect(api.change.mock.calls).toEqual([
      [1, 'First', expected],
      [3, 'Third', expected],
    ])
    expect(toast.success).toHaveBeenCalledWith(
      '2 strategies changed. New trades use it from the next candle.'
    )
    await waitFor(() => expect(screen.queryByLabelText('Stop loss, %')).toBeNull())
  })

  it('stays open and names the strategy that was refused', async () => {
    api.change.mockImplementation(async (id: number) => {
      if (id === 2) throw new Error('The stop loss is wider than your money allows.')
    })
    await open()
    await userEvent.click(screen.getByRole('checkbox', { name: 'First' }))
    await userEvent.click(screen.getByRole('checkbox', { name: 'Second' }))
    type('Stop loss, %', '4')
    await userEvent.click(button('Save'))
    expect(await screen.findByRole('alert')).toHaveTextContent('wider than your money allows')
    expect(toast.success).toHaveBeenCalledWith(
      '1 strategy changed. New trades use it from the next candle.'
    )
  })

  it('does not save a value outside its limits', async () => {
    await open()
    await userEvent.click(screen.getByRole('checkbox', { name: 'First' }))
    type('Stop loss, %', '500')
    expect(screen.getByRole('alert')).toHaveTextContent('Enter a number from 0 to 100.')
    expect(button('Save')).toBeDisabled()
  })

  it('leaves out a strategy whose own changes are still open', async () => {
    await open([2])
    expect(screen.getByRole('checkbox', { name: /^Second/ })).toBeDisabled()
    expect(screen.getByText('Save its open changes first')).toBeVisible()
  })
})
