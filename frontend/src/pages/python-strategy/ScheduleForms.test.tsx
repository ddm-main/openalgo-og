import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactElement } from 'react'
import { Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { pythonStrategyApi } from '@/api/python-strategy'
import { render, screen, userEvent, waitFor } from '@/test/test-utils'
import type { PythonStrategy, StrategyExchangeList } from '@/types/python-strategy'
import NewPythonStrategy from './NewPythonStrategy'
import SchedulePythonStrategy from './SchedulePythonStrategy'

vi.mock('@/api/python-strategy', () => ({
  pythonStrategyApi: {
    getExchanges: vi.fn(),
    getStrategy: vi.fn(),
    scheduleStrategy: vi.fn(),
    uploadStrategy: vi.fn(),
  },
}))
vi.mock('@/utils/toast', () => ({ showToast: { success: vi.fn(), error: vi.fn() } }))

const api = vi.mocked(pythonStrategyApi)
const stockBroker: StrategyExchangeList = {
  exchanges: [
    {
      value: 'NSE',
      label: 'NSE Equity',
      description: 'Equity',
      start_time: '09:15',
      end_time: '15:30',
      window: '09:15-15:30',
    },
    {
      value: 'NFO',
      label: 'NFO F&O',
      description: 'NSE F&O',
      start_time: '09:15',
      end_time: '15:40',
      window: '09:15-15:40',
    },
  ],
  default: 'NSE',
}

/** A broker that trades one exchange, and not the one the form opens on. */
const commodityBroker: StrategyExchangeList = {
  exchanges: [
    {
      value: 'MCX',
      label: 'MCX Commodity',
      description: 'Commodity',
      start_time: '09:00',
      end_time: '23:55',
      window: '09:00-23:55',
    },
  ],
  default: 'MCX',
}

const strategy = (overrides: Partial<PythonStrategy>): PythonStrategy =>
  ({
    id: 'c1',
    name: 'Nifty bot',
    status: 'scheduled',
    exchange: 'NSE',
    schedule_start_time: '09:15',
    schedule_stop_time: '15:30',
    schedule_days: ['mon', 'tue', 'wed', 'thu', 'fri'],
    ...overrides,
  }) as PythonStrategy

function renderAt(path: string, routePath: string, page: ReactElement) {
  window.history.pushState(null, '', path)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <Routes>
        <Route path={routePath} element={page} />
        <Route path="/python" element={<p>strategy list</p>} />
      </Routes>
    </QueryClientProvider>
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  api.getExchanges.mockResolvedValue(stockBroker)
  api.scheduleStrategy.mockResolvedValue({ status: 'success', message: 'ok' })
  api.uploadStrategy.mockResolvedValue({ status: 'success', message: 'ok' })
})
afterEach(() => window.history.pushState(null, '', '/'))

describe('the /python schedule forms', () => {
  it('moves the dropdown and the times to the broker default together', async () => {
    // The dropdown loses NSE when the list arrives and falls back to its only
    // option, so the times must reach that exchange in the same commit.
    api.getExchanges.mockResolvedValue(commodityBroker)
    const mismatches: string[] = []
    const view = renderAt('/python/new', '/python/new', <NewPythonStrategy />)
    const observer = new MutationObserver(() => {
      const select = view.container.querySelector<HTMLSelectElement>('#exchange')
      const stop = view.container.querySelector<HTMLInputElement>('#stopTime')
      if (select?.value === 'MCX' && stop?.value !== '23:55') {
        mismatches.push(`dropdown on MCX with a stop time of ${stop?.value}`)
      }
    })
    observer.observe(view.container, { subtree: true, childList: true, attributes: true })
    try {
      await waitFor(() => expect(screen.getByLabelText('Stop Time (IST)')).toHaveValue('23:55'))
    } finally {
      observer.disconnect()
    }
    expect(screen.getByLabelText('Exchange')).toHaveValue('MCX')
    expect(mismatches).toEqual([])
  })

  it('keeps the exchange a strategy was saved with even when the broker list lacks it', async () => {
    api.getExchanges.mockResolvedValue(commodityBroker)
    api.getStrategy.mockResolvedValue(strategy({ exchange: 'NSE' }))
    renderAt('/python/c1/schedule', '/python/:strategyId/schedule', <SchedulePythonStrategy />)

    await waitFor(() => expect(screen.getByLabelText('Exchange')).toHaveValue('NSE'))
  })

  it('refuses to save a schedule with no stop time', async () => {
    const user = userEvent.setup()
    api.getStrategy.mockResolvedValue(strategy({}))
    renderAt('/python/c1/schedule', '/python/:strategyId/schedule', <SchedulePythonStrategy />)

    const stop = await screen.findByLabelText(/Stop Time/)
    await user.clear(stop)
    await user.click(screen.getByRole('button', { name: 'Save Schedule' }))
    expect(api.scheduleStrategy).not.toHaveBeenCalled()
  })

  it('starts a new strategy on NSE with a start and stop time', async () => {
    const user = userEvent.setup()
    renderAt('/python/new', '/python/new', <NewPythonStrategy />)

    await waitFor(() => expect(screen.getByRole('option', { name: 'NFO F&O' })).toBeInTheDocument())
    expect(screen.getByLabelText('Exchange')).toHaveValue('NSE')

    await user.type(screen.getByLabelText('Strategy Name'), 'Nifty bot')
    await user.upload(
      screen.getByLabelText('Python Script'),
      new File(['print(1)'], 'bot.py', { type: 'text/x-python' })
    )
    await user.click(screen.getByRole('button', { name: 'Upload Strategy' }))

    await waitFor(() => expect(api.uploadStrategy).toHaveBeenCalledOnce())
    expect(api.uploadStrategy.mock.calls[0][2]).toEqual({
      start_time: '09:00',
      stop_time: '16:00',
      days: ['mon', 'tue', 'wed', 'thu', 'fri'],
      exchange: 'NSE',
    })
  })

  it('saves an NSE schedule unchanged', async () => {
    const user = userEvent.setup()
    api.getStrategy.mockResolvedValue(
      strategy({
        exchange: 'NSE',
        schedule_start_time: '09:15',
        schedule_stop_time: '09:15',
        schedule_days: ['mon', 'tue', 'wed', 'thu', 'fri'],
      })
    )
    renderAt('/python/c1/schedule', '/python/:strategyId/schedule', <SchedulePythonStrategy />)

    await waitFor(() => expect(screen.getByLabelText(/Stop Time/)).toHaveValue('09:15'))
    await user.click(screen.getByRole('button', { name: 'Save Schedule' }))

    await waitFor(() =>
      expect(api.scheduleStrategy).toHaveBeenCalledWith('c1', {
        start_time: '09:15',
        stop_time: '09:15',
        days: ['mon', 'tue', 'wed', 'thu', 'fri'],
        exchange: 'NSE',
      })
    )
  })
})
