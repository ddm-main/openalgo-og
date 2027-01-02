import { beforeEach, expect, it, vi } from 'vitest'
import type { SavedSetup } from '@/api/trade-setups'
import { renderWithQuery } from '@/test/queryRender'
import { screen, userEvent, waitFor } from '@/test/test-utils'
import { OwnTrades } from './OwnTrades'

const api = vi.hoisted(() => ({ study: vi.fn() }))
vi.mock('@/api/trade-desk', async (original) => ({
  ...(await original<typeof import('@/api/trade-desk')>()),
  tradeDeskApi: api,
}))

beforeEach(() => {
  api.study.mockReset().mockReturnValue(new Promise(() => {}))
})

it('moves on to the new day after midnight, until every day is asked for', async () => {
  const setup = { id: 4 } as SavedSetup
  const { rerender } = renderWithQuery(<OwnTrades setup={setup} today="2026-12-23" />)
  await waitFor(() => expect(api.study).toHaveBeenLastCalledWith(setup.id, 'sandbox', '2026-12-23'))

  rerender(<OwnTrades setup={setup} today="2026-12-24" />)
  await waitFor(() => expect(api.study).toHaveBeenLastCalledWith(setup.id, 'sandbox', '2026-12-24'))

  await userEvent.click(screen.getByRole('button', { name: 'All days' }))
  await waitFor(() => expect(api.study).toHaveBeenLastCalledWith(setup.id, 'sandbox', null))
  await userEvent.click(screen.getByRole('button', { name: 'Only today' }))
  expect(screen.getByRole('button', { name: 'All days' })).toBeInTheDocument()
})
