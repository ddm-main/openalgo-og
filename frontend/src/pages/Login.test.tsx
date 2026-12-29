import { render } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, userEvent, waitFor } from '@/test/test-utils'
import Login from './Login'

const asked: { url: string; body: unknown }[] = []

/** The sign-in server. `replies` answers an address in place of the usual answer. */
function serve(replies: Record<string, unknown> = {}) {
  const usual: Record<string, unknown> = {
    '/auth/check-setup': { status: 'success', needs_setup: false, remembered: false },
    '/auth/csrf-token': { csrf_token: 'tok' },
    '/auth/login': { status: 'success' },
  }
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      asked.push({ url, body: init?.body })
      const body = replies[url] ?? usual[url]
      return new Response(JSON.stringify(body ?? { status: 'error' }), {
        status: body === undefined ? 401 : 200,
        headers: { 'content-type': 'application/json' },
      })
    })
  )
}

function show() {
  render(
    <MemoryRouter initialEntries={['/login']}>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="/broker" element={<p>Select Broker</p>} />
        <Route path="/broker/kotak/totp" element={<p>Kotak code</p>} />
      </Routes>
    </MemoryRouter>
  )
  return userEvent.setup()
}

beforeEach(() => {
  asked.length = 0
  localStorage.clear()
})
afterEach(() => vi.unstubAllGlobals())

describe('Login', () => {
  it('asks a browser that stays signed in for nothing but the broker code', async () => {
    const saved = { status: 'success', redirect: '/broker/kotak/totp' }
    serve({
      '/auth/check-setup': { status: 'success', needs_setup: false, remembered: true },
      '/auth/login/remembered': saved,
    })
    show()
    expect(await screen.findByText('Kotak code')).toBeInTheDocument()
  })

  it('shows the form with the user name when the password is needed again', async () => {
    localStorage.setItem('openalgo-username', 'trader')
    serve({ '/auth/check-setup': { status: 'success', needs_setup: false, remembered: true } })
    show()
    expect(await screen.findByLabelText('Username')).toHaveValue('trader')
    expect(screen.getByRole('checkbox')).toBeChecked()
  })

  it('stays signed in only when that is ticked, and keeps no password', async () => {
    serve()
    const user = show()
    await user.type(await screen.findByLabelText('Username'), 'trader')
    await user.type(screen.getByLabelText('Password'), 'secret-word')
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByText('Select Broker')).toBeInTheDocument()
    const form = asked.find(({ url }) => url === '/auth/login')?.body as FormData
    expect(form.get('remember')).toBe('1')
    expect(localStorage.getItem('openalgo-username')).toBe('trader')
    expect(JSON.stringify({ ...localStorage })).not.toContain('secret-word')
  })

  it('forgets the user name when it is not ticked', async () => {
    localStorage.setItem('openalgo-username', 'trader')
    serve()
    const user = show()
    await user.type(await screen.findByLabelText('Password'), 'secret-word')
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    await waitFor(() => expect(localStorage.getItem('openalgo-username')).toBeNull())
    const form = asked.find(({ url }) => url === '/auth/login')?.body as FormData
    expect(form.get('remember')).toBeNull()
  })

  it('goes to the broker code when signed in without a broker', async () => {
    serve({
      '/auth/session-status': { status: 'success', authenticated: true, logged_in: false },
      '/auth/broker/saved': { status: 'success', brokers: ['kotak'], last: 'kotak' },
    })
    show()
    expect(await screen.findByText('Kotak code')).toBeInTheDocument()
  })
})
