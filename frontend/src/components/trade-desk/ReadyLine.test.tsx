import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ReadyPart } from '@/api/trade-desk'
import { renderWithQuery } from '@/test/queryRender'
import { screen } from '@/test/test-utils'
import { ReadyLine } from './ReadyLine'

const api = vi.hoisted(() => ({ ready: vi.fn() }))
vi.mock('@/api/trade-desk', async (original) => ({
  ...(await original<typeof import('@/api/trade-desk')>()),
  tradeDeskApi: api,
}))

const broker: ReadyPart = { name: 'broker', label: 'Broker', ok: true, words: 'Logged in today.' }
const on: ReadyPart = { name: 'strategies', label: 'Strategies', ok: true, words: '2 running.' }

const show = () => renderWithQuery(<ReadyLine kinds={['stock', 'swing']} section="stock" />)

describe('ReadyLine', () => {
  beforeEach(() => vi.clearAllMocks())

  it('says that everything is ready', async () => {
    api.ready.mockResolvedValue({ closed: null, parts: [broker, on] })
    show()
    expect(await screen.findByText('Ready for market')).toBeVisible()
    expect(screen.getByText('Strategies: 2 running.')).toBeVisible()
    expect(screen.queryByRole('link')).toBeNull()
    expect(api.ready).toHaveBeenCalledWith(['stock', 'swing'])
  })

  it('names only what is missing, with a link to put it right', async () => {
    const words = 'Log in to your broker for today.'
    api.ready.mockResolvedValue({ closed: null, parts: [{ ...broker, ok: false, words }, on] })
    show()
    expect(await screen.findByText('Not ready')).toBeVisible()
    expect(screen.getByRole('link', { name: `Broker: ${words}` })).toHaveAttribute(
      'href',
      '/broker'
    )
    expect(screen.queryByText(/2 running/)).toBeNull()
  })

  it('says when the market opens next, and nothing about being ready', async () => {
    api.ready.mockResolvedValue({ closed: 'The market is closed today.', parts: [] })
    show()
    expect(await screen.findByText('The market is closed today.')).toBeVisible()
    expect(screen.queryByText('Ready for market')).toBeNull()
  })

  it('never calls it ready when it could not check', async () => {
    api.ready.mockRejectedValue(new Error('Your session has expired. Please log in again.'))
    show()
    expect(await screen.findByText(/session has expired/)).toBeVisible()
    expect(screen.queryByText('Ready for market')).toBeNull()
  })
})
