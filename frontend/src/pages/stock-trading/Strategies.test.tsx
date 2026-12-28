import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { SavedSetup, SetupConfig, SetupRecord, SetupVersion } from '@/api/trade-setups'
import { renderWithQuery } from '@/test/queryRender'
import { refusal } from '@/test/refusal'
import { fireEvent, screen, userEvent, waitFor, within } from '@/test/test-utils'
import Strategies from './Strategies'
import { savedSetup, settings } from './setupFixture'

const api = vi.hoisted(() => ({
  setups: vi.fn(),
  add: vi.fn(),
  change: vi.fn(),
  remove: vi.fn(),
  cost: vi.fn(),
  records: vi.fn(),
  versions: vi.fn(),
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
  api.records.mockResolvedValue({})
  api.cost.mockReturnValue(new Promise(() => {}))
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

const press = (name: string) => userEvent.click(screen.getByRole('button', { name }))

/** The page with the first strategy's settings open. */
async function open(section: 'stock' | 'option' = 'stock') {
  renderWithQuery(<Strategies section={section} />)
  await userEvent.click(await screen.findByRole('button', { name: 'Configure First' }))
}

describe('Strategies', () => {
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

  it.each([
    [['sandbox'], 'Strategy saved. New trades use it from the next candle.'],
    [[], 'Strategy saved. It is not running. Press Run on this page to start it.'],
  ])('says after a save whether the strategy is running: %j', async (running, said) => {
    api.records.mockResolvedValue({ 1: { test: null, sandbox: null, live: null, running } })
    await open()
    type('Start a trade when, Crossover: Fast length', '12')
    await press('Save')
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith(said))
  })

  it('refuses to save while a number is empty', async () => {
    await open()
    type('Start a trade when, Crossover: Fast length', '')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Enter a number here.')
    expect(screen.getByLabelText('Start a trade when, Crossover: Fast length')).toHaveFocus()
    expect(api.change).not.toHaveBeenCalled()
  })

  it('marks a number outside its limits as it is typed, and goes to it from another part', async () => {
    await open()
    await userEvent.click(screen.getByRole('tab', { name: 'Exit' }))
    type('Stop loss: Distance', '400')
    const field = screen.getByLabelText('Stop loss: Distance')
    expect(field).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByRole('alert')).toHaveTextContent('Enter a number from 0 to 100.')
    await userEvent.click(screen.getByRole('tab', { name: /Quantity/ }))
    expect(screen.getByRole('tab', { name: /^Exit ?, needs a change$/ })).toBeVisible()
    expect(screen.getByText(/^Stop loss, Distance: Enter a number/)).toBeVisible()
    await press('Show it')
    expect(screen.getByLabelText('Stop loss: Distance')).toHaveFocus()
    type('Stop loss: Distance', '4')
    expect(screen.queryByRole('alert')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Show it' })).toBeNull()
  })

  it('opens the part and the hidden line that hold the setting the server refused', async () => {
    api.change.mockRejectedValueOnce(refusal('Skip past is too low.', 'entry.most_run_pct'))
    await open()
    await userEvent.click(screen.getByRole('tab', { name: 'Exit' }))
    type('Stop loss: Distance', '4')
    await press('Save')
    const said = await screen.findByRole('alert')
    expect(said).toHaveTextContent('Skip past is too low.')
    expect(said.parentElement).toContainElement(screen.getByLabelText('Entry: Skip past'))
    expect(screen.getByLabelText('Entry: Skip past')).toHaveFocus()
    expect(toast.error).not.toHaveBeenCalled()
    type('Entry: Skip past', '3')
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('marks what the server finds wrong while the strategy is being changed', async () => {
    api.cost.mockRejectedValue(
      refusal('The fast length must be shorter.', 'entry.trigger.values.fast')
    )
    await open()
    type('Start a trade when, Crossover: Fast length', '60')
    expect(await screen.findByRole('alert')).toHaveTextContent('The fast length must be shorter.')
  })

  it('cannot keep a wrong number in a setting that is turned off or no longer applies', async () => {
    await open()
    await userEvent.click(screen.getByRole('tab', { name: 'Exit' }))
    fireEvent.change(screen.getByLabelText('Stop loss: Set by'), { target: { value: 'atr' } })
    type('Stop loss: ATR length', '')
    fireEvent.change(screen.getByLabelText('Stop loss: Set by'), { target: { value: 'percent' } })
    await userEvent.click(screen.getByRole('switch', { name: 'Target' }))
    type('Target: Gain', '900')
    await userEvent.click(screen.getByRole('switch', { name: 'Target' }))
    type('Stop loss: Distance', '4')
    await press('Save')
    await waitFor(() => expect(api.change).toHaveBeenCalled())
    expect(api.change.mock.calls[0][2].exits).toMatchObject({
      stop: { type: 'percent', value: 4, atr_length: 14 },
      target: { on: false, gain: 2 },
    })
  })

  it('keeps exits that are off behind one line', async () => {
    await open()
    await userEvent.click(screen.getByRole('tab', { name: 'Exit' }))
    expect(screen.queryByRole('switch', { name: 'Opposite signal' })).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: /^More exits ?2, all off$/ }))
    await userEvent.click(screen.getByRole('switch', { name: 'Opposite signal' }))
    expect(screen.getByRole('combobox', { name: 'Opposite signal' })).toHaveValue('trend')
    expect(screen.getByRole('button', { name: /^More exits ?1 on$/ })).toBeVisible()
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

  it('shows a setting only when it applies, and hides a rule that is off', async () => {
    await open()
    await userEvent.click(screen.getByRole('tab', { name: 'Exit' }))
    expect(screen.queryByLabelText('Stop loss: ATR length')).toBeNull()
    fireEvent.change(screen.getByLabelText('Stop loss: Set by'), { target: { value: 'atr' } })
    expect(screen.getByLabelText('Stop loss: ATR length')).toHaveValue(14)
    expect(screen.queryByLabelText('Target: Gain')).toBeNull()
    await userEvent.click(screen.getByRole('switch', { name: 'Target' }))
    expect(screen.getByLabelText('Target: Gain')).toBeEnabled()
  })

  it('offers no switch to turn the stop loss off', async () => {
    await open()
    await userEvent.click(screen.getByRole('tab', { name: 'Exit' }))
    expect(screen.queryByRole('switch', { name: 'Stop loss' })).toBeNull()
  })

  it('keeps unsaved changes while another strategy is looked at', async () => {
    await open()
    type('Start a trade when, Crossover: Fast length', '7')
    await press('Close')
    expect(screen.getByRole('row', { name: /First.*Changes not saved/ })).toBeVisible()
    await press('Configure Second')
    expect(screen.getByLabelText('Start a trade when, Crossover: Fast length')).toHaveValue(10)
    await press('Close')
    await press('Configure First')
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
    await waitFor(() =>
      expect(screen.queryByRole('button', { name: 'Configure First' })).toBeNull()
    )
    expect(screen.getByRole('button', { name: 'Configure Second' })).toBeVisible()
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

  it('adds and removes a date to skip', async () => {
    await open()
    await userEvent.click(screen.getByRole('tab', { name: 'Times' }))
    await press('More settings')
    expect(screen.getByRole('button', { name: 'Add date' })).toBeDisabled()
    for (const day of ['2027-04-08', '2027-02-01', '2027-02-01', '2027-03-01']) {
      type('Times: Do not trade on', day)
      await press('Add date')
    }
    await press('Remove 1 March 2027')
    await press('Save')
    await waitFor(() => expect(api.change).toHaveBeenCalled())
    expect(api.change.mock.calls[0][2].times.skip_dates).toBe('2027-02-01, 2027-04-08')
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

  it('keeps an unsaved change while the swing strategies are looked at', async () => {
    await open()
    type('Start a trade when, Crossover: Fast length', '7')
    api.setups.mockImplementation(async (kind: string) => ({
      setups: kind === 'swing' ? [savedSetup(5, 'Daily trend')] : structuredClone(stored),
      settings,
    }))
    await press('Close')
    await userEvent.click(screen.getByRole('radio', { name: 'Swing' }))
    await screen.findByRole('button', { name: 'Configure Daily trend' })
    expect(api.setups).toHaveBeenCalledWith('swing')
    await userEvent.click(screen.getByRole('radio', { name: 'Intraday' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Configure First' }))
    expect(screen.getByLabelText('Start a trade when, Crossover: Fast length')).toHaveValue(7)
  })

  it('shows which option to buy for option strategies, and tests them in their own section', async () => {
    const setup = savedSetup(1, 'First')
    setup.config.option = { steps: 0 }
    api.setups.mockResolvedValue({
      setups: [setup],
      settings: { ...settings, option: [{ ...settings.quantity[0], id: 'steps', label: 'Steps' }] },
    })
    await open('option')
    expect(api.setups).toHaveBeenCalledWith('option')
    await userEvent.click(screen.getByRole('tab', { name: 'Option' }))
    type('Which option: Steps', '2')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(api.change.mock.calls[0]?.[2].option).toEqual({ steps: 2 }))
  })

  it('shows how often each strategy won, in a past test, in Sandbox and in Live', async () => {
    const figures = {
      name: 'First',
      win_rate: 25,
      charges: 80,
      profit_factor: 0.5,
      largest_fall: 9,
    }
    const record: SetupRecord = {
      test: {
        ...figures,
        id: 4,
        trades: 4,
        wins: 1,
        net: -1234,
        from: '2026-12-11',
        to: '2026-12-24',
        days: 10,
        changed: true,
      },
      sandbox: { trades: 2, wins: 2, net: 500, charges: 40, days: 1 },
      live: null,
      running: ['sandbox'],
    }
    api.records.mockResolvedValue({ 1: record, 2: { test: null, sandbox: null, live: null } })
    renderWithQuery(<Strategies section="option" />)
    const tested = await screen.findByRole('cell', { name: /25%.*1 of 4 won/ })
    expect(within(tested).getByText('-₹1,234')).toHaveClass('text-loss')
    const first = within(screen.getByRole('row', { name: /First/ }))
    expect(first.getByText('₹500')).toHaveClass('text-profit')
    expect(first.getByText('Crossover + Trend')).toBeVisible()
    expect(first.getByText('Sandbox')).toBeVisible()
    expect(
      first.getByRole('link', { name: '11 Dec to 24 Dec, before your changes' })
    ).toHaveAttribute('href', '/option-trading/past-tests?test=4')
    expect(first.getByRole('link', { name: 'Test First' })).toHaveAttribute(
      'href',
      '/option-trading/past-tests?new=1&kind=option'
    )
    expect(first.getByRole('link', { name: 'Run First' })).toHaveAttribute(
      'href',
      '/option-trading/run?start=1'
    )
  })

  it('shows what each version changed and made, and puts an older one back', async () => {
    const older = savedSetup(1, 'First').config
    older.entry.trigger.values.fast = 5
    const version = { test: null, sandbox: null, live: null }
    const versions: SetupVersion[] = [
      {
        ...version,
        id: 2,
        saved_at: '2026-12-26T10:00:00+05:30',
        config: savedSetup(1, 'First').config,
        sandbox: { trades: 4, wins: 1, net: -320 },
      },
      {
        ...version,
        id: 1,
        saved_at: '2026-12-21T09:00:00+05:30',
        config: older,
        test: {
          id: 8,
          from: '2026-12-14',
          to: '2026-12-18',
          days: 5,
          trades: 10,
          wins: 6,
          win_rate: 60,
          net: 900,
          charges: 50,
          profit_factor: 1.5,
          largest_fall: 100,
        },
      },
    ]
    api.versions.mockResolvedValue(versions)
    await open()
    await press('History')
    const rows = await screen.findAllByRole('heading', { level: 3 })
    expect(rows.map((row) => row.textContent)).toEqual([
      expect.stringMatching(/26 Dec/),
      expect.stringMatching(/21 Dec/),
    ])
    const [now, before] = within(screen.getByRole('list', { name: 'Versions' }))
      .getAllByRole('heading', { level: 3 })
      .map((heading) => heading.closest('li') as HTMLElement)
    expect(now).toHaveTextContent('In use')
    expect(now).toHaveTextContent(
      'Start a trade when: Crossover (Fast length 5, Slow length 50) to Crossover (Fast length 10, Slow length 50)'
    )
    expect(now).toHaveTextContent('-₹320, 1 of 4 won')
    expect(before).toHaveTextContent('₹900, 6 of 10 won')
    expect(within(before).getByRole('link')).toHaveAttribute(
      'href',
      '/stock-trading/past-tests?test=8'
    )
    expect(within(now).queryByRole('button', { name: /Use the version/ })).toBeNull()
    await userEvent.click(within(before).getByRole('button', { name: /Use the version/ }))
    // Back in the form, and in use only once it is saved.
    expect(screen.getByLabelText('Start a trade when, Crossover: Fast length')).toHaveValue(5)
    expect(api.change).not.toHaveBeenCalled()
    await press('Save')
    await waitFor(() => expect(api.change).toHaveBeenCalledWith(1, 'First', older))
  })

  it('starts a new strategy from a saved one, with the entry signal chosen', async () => {
    renderWithQuery(<Strategies section="stock" />)
    await userEvent.click(await screen.findByRole('button', { name: 'New strategy' }))
    expect(screen.getByRole('button', { name: 'Create' })).toBeDisabled()
    type('Name', 'Mine')
    fireEvent.change(screen.getByLabelText('Start from'), { target: { value: '2' } })
    fireEvent.change(screen.getByLabelText('Start a trade when'), { target: { value: 'trend' } })
    await press('Create')
    const expected = savedSetup(2, 'Second').config
    expected.entry.trigger = { rule: 'trend', values: { length: 10 } }
    await waitFor(() => expect(api.add).toHaveBeenCalledWith('stock', 'Mine', expected))
    // Its settings open at once, to change the rest.
    expect(await screen.findByLabelText('Name')).toHaveValue('Mine')
  })
})
