import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { SavedSetup, SetupConfig } from '@/api/trade-setups'
import { renderWithQuery } from '@/test/queryRender'
import { fireEvent, screen, userEvent, waitFor } from '@/test/test-utils'
import { savedSetup, settings } from './setupFixture'
import TradeSetups from './TradeSetups'

const api = vi.hoisted(() => ({
  setups: vi.fn(),
  add: vi.fn(),
  change: vi.fn(),
  remove: vi.fn(),
  cost: vi.fn(),
}))
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))

vi.mock('@/api/trade-setups', async (original) => ({
  ...(await original<typeof import('@/api/trade-setups')>()),
  tradeSetupsApi: api,
}))
vi.mock('@/utils/toast', () => ({ showToast: toast }))

/** Holds what the page saves, so a reload shows it. */
let stored: SavedSetup[]

beforeEach(() => {
  vi.clearAllMocks()
  stored = [savedSetup(1, 'First'), savedSetup(2, 'Second')]
  api.setups.mockImplementation(async () => ({ setups: structuredClone(stored), settings }))
  api.change.mockImplementation(async (id: number, name: string, config: SetupConfig) => {
    stored = stored.map((setup) => (setup.id === id ? { ...setup, name, config } : setup))
  })
  api.add.mockImplementation(async (_kind: string, name: string, config: SetupConfig) => {
    stored = [...stored, { ...savedSetup(3, name), config }]
    return 3
  })
})

const type = (name: string, value: string) =>
  fireEvent.change(screen.getByLabelText(name), { target: { value } })

async function open(section: 'stock' | 'option' = 'stock') {
  renderWithQuery(<TradeSetups section={section} />)
  await screen.findByRole('heading', { name: 'First' })
}

describe('TradeSetups', () => {
  it('saves a changed indicator value and nothing else', async () => {
    await open()
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled()
    type('Start a trade when, Crossover: Fast length', '12')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    const expected = savedSetup(1, 'First').config
    expected.entry.trigger.values.fast = 12
    await waitFor(() => expect(api.change).toHaveBeenCalledWith(1, 'First', expected))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled())
  })

  it('refuses to save while a number is empty', async () => {
    await open()
    type('Start a trade when, Crossover: Fast length', '')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith('Fill in every number before saving.')
    )
    expect(api.change).not.toHaveBeenCalled()
  })

  it('starts a trade only on a rule that has a direction', async () => {
    await open()
    const options = (name: string) =>
      Array.from((screen.getByLabelText(name) as HTMLSelectElement).options, (o) => o.value)
    expect(options('Start a trade when')).toEqual(['cross', 'trend'])
    expect(options('Confirmation 1')).toEqual(['cross', 'trend', 'strength'])
  })

  it('gives a newly chosen rule its own starting values', async () => {
    await open()
    fireEvent.change(screen.getByLabelText('Confirmation 1'), { target: { value: 'strength' } })
    expect(screen.getByLabelText('Confirmation 1, Strength: Above')).toHaveValue(20)
    expect(screen.queryByLabelText('Confirmation 1, Trend: Length')).toBeNull()
  })

  it('adds confirmations up to the most allowed and removes one', async () => {
    await open()
    await userEvent.click(screen.getByRole('button', { name: 'Add a confirmation' }))
    expect(screen.getByLabelText('Confirmation 2')).toHaveValue('cross')
    expect(screen.getByRole('button', { name: 'Add a confirmation' })).toBeDisabled()
    await userEvent.click(screen.getByRole('button', { name: 'Remove confirmation 1' }))
    expect(screen.getByLabelText('Confirmation 1')).toHaveValue('cross')
    expect(screen.queryByLabelText('Confirmation 2')).toBeNull()
  })

  it('shows a setting only when it applies, and rests a rule that is off', async () => {
    await open()
    await userEvent.click(screen.getByRole('tab', { name: 'Exit' }))
    expect(screen.queryByLabelText('Stop loss: ATR length')).toBeNull()
    fireEvent.change(screen.getByLabelText('Stop loss: Set by'), { target: { value: 'atr' } })
    expect(screen.getByLabelText('Stop loss: ATR length')).toHaveValue(14)
    expect(screen.getByLabelText('Target: Gain')).toBeDisabled()
    await userEvent.click(screen.getByRole('switch', { name: 'Target' }))
    expect(screen.getByLabelText('Target: Gain')).toBeEnabled()
  })

  it('offers no switch to turn the stop loss off', async () => {
    await open()
    await userEvent.click(screen.getByRole('tab', { name: 'Exit' }))
    expect(screen.queryByRole('switch', { name: 'Stop loss' })).toBeNull()
  })

  it('keeps unsaved changes while another setup is looked at', async () => {
    await open()
    type('Start a trade when, Crossover: Fast length', '7')
    fireEvent.change(screen.getByLabelText('Setup to change'), { target: { value: '2' } })
    expect(screen.getByLabelText('Start a trade when, Crossover: Fast length')).toHaveValue(10)
    fireEvent.change(screen.getByLabelText('Setup to change'), { target: { value: '1' } })
    expect(screen.getByLabelText('Start a trade when, Crossover: Fast length')).toHaveValue(7)
  })

  it('saves a copy under a free name and moves to it', async () => {
    stored.push(savedSetup(9, 'Copy of First'))
    await open()
    await userEvent.click(screen.getByRole('button', { name: 'Save as a copy' }))
    await screen.findByRole('heading', { name: 'Copy of First 2' })
    expect(api.add).toHaveBeenCalledTimes(1)
  })

  it('deletes only after it is confirmed', async () => {
    api.remove.mockImplementation(async (id: number) => {
      stored = stored.filter((setup) => setup.id !== id)
    })
    await open()
    await userEvent.click(screen.getByRole('button', { name: 'Delete' }))
    expect(api.remove).not.toHaveBeenCalled()
    await userEvent.click(await screen.findByRole('button', { name: 'Delete' }))
    await screen.findByRole('heading', { name: 'Second' })
    expect(api.remove).toHaveBeenCalledWith(1)
  })

  it("shows the server's reason when a save is refused", async () => {
    api.change.mockRejectedValueOnce(new Error('Stop loss: Distance must be between 0 and 1.'))
    await open()
    type('Start a trade when, Crossover: Fast length', '12')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith('Stop loss: Distance must be between 0 and 1.')
    )
    expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled()
  })

  it('asks for the names only when the stocks are chosen by hand', async () => {
    await open()
    expect(screen.queryByLabelText('Entry: Names')).toBeNull()
    fireEvent.change(screen.getByLabelText('Entry: Stocks'), { target: { value: 'chosen' } })
    type('Entry: Names', 'SBIN, INFY')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(api.change).toHaveBeenCalled())
    expect(api.change.mock.calls[0][2].entry).toMatchObject({
      stocks: 'chosen',
      symbols: 'SBIN, INFY',
    })
  })

  it('keeps an unsaved change while the swing setups are looked at', async () => {
    await open()
    type('Start a trade when, Crossover: Fast length', '7')
    api.setups.mockImplementation(async (kind: string) => ({
      setups: kind === 'swing' ? [savedSetup(5, 'Daily trend')] : structuredClone(stored),
      settings,
    }))
    await userEvent.click(screen.getByRole('radio', { name: 'Swing' }))
    await screen.findByRole('heading', { name: 'Daily trend' })
    expect(api.setups).toHaveBeenCalledWith('swing')
    await userEvent.click(screen.getByRole('radio', { name: 'Intraday' }))
    await screen.findByRole('heading', { name: 'First' })
    expect(screen.getByLabelText('Start a trade when, Crossover: Fast length')).toHaveValue(7)
  })

  it('shows which option to buy for option setups, and tests them in their own section', async () => {
    const setup = savedSetup(1, 'First')
    setup.config.option = { steps: 0 }
    api.setups.mockResolvedValue({
      setups: [setup],
      settings: { ...settings, option: [{ ...settings.quantity[0], id: 'steps', label: 'Steps' }] },
    })
    await open('option')
    expect(api.setups).toHaveBeenCalledWith('option')
    expect(screen.getByRole('link', { name: 'Test on past days' })).toHaveAttribute(
      'href',
      '/option-trading/past-tests'
    )
    await userEvent.click(screen.getByRole('tab', { name: 'Option' }))
    type('Which option: Steps', '2')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(api.change.mock.calls[0]?.[2].option).toEqual({ steps: 2 }))
  })
})
