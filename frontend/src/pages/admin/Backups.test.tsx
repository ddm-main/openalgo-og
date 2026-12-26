import { act, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { BackupsResponse } from '@/types/admin'

const api = vi.hoisted(() => ({ getBackups: vi.fn(), startBackup: vi.fn() }))
vi.mock('@/api/admin', () => ({ adminApi: api }))

import Backups from './Backups'

const EMPTY: BackupsResponse = {
  running: false,
  error: null,
  folder: '/home/trader/OpenAlgo Backups/openalgo',
  keep_automatic: 14,
  backups: [],
}
const MADE: BackupsResponse = {
  ...EMPTY,
  backups: [
    {
      name: 'openalgo-2026-12-26-180000-000000-manual.zip',
      kind: 'manual',
      made_at: '2026-12-26T18:00:00+05:30',
      size: 12_300_000,
    },
  ],
}

async function renderPage() {
  render(
    <MemoryRouter>
      <Backups />
    </MemoryRouter>
  )
  await act(async () => {})
}

describe('Backups', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    api.getBackups.mockReset()
    api.startBackup.mockReset().mockResolvedValue(undefined)
  })
  afterEach(() => vi.useRealTimers())

  it('follows a backup until its file is listed', async () => {
    api.getBackups
      .mockResolvedValueOnce(EMPTY)
      .mockResolvedValueOnce({ ...EMPTY, running: true })
      .mockResolvedValue(MADE)
    await renderPage()
    expect(screen.getByText(/No backup yet/)).toBeInTheDocument()

    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Back up now' })))
    expect(screen.getByRole('button', { name: 'Backing up' })).toBeDisabled()

    await act(async () => vi.advanceTimersByTimeAsync(1500))
    expect(screen.getByText('12.3 MB')).toBeInTheDocument()
    expect(screen.getByText('Made by you')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Back up now' })).toBeEnabled()
  })

  it('says why a backup was not made', async () => {
    api.getBackups.mockResolvedValue({ ...EMPTY, error: 'Historify is busy.' })
    await renderPage()
    expect(screen.getByRole('alert')).toHaveTextContent('Historify is busy.')
  })

  it('shows the reason, not an empty list, when the folder cannot be read', async () => {
    api.getBackups.mockRejectedValue({ response: { data: { message: 'Check the disk.' } } })
    await renderPage()
    expect(screen.getByRole('alert')).toHaveTextContent('Check the disk.')
    expect(screen.queryByText(/No backup yet/)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Back up now' })).toBeDisabled()
  })
})
