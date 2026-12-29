import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { syncBrokerSession } from '@/components/auth/AuthSync'
import BrokerTOTP from './BrokerTOTP'

vi.mock('@/components/auth/AuthSync', () => ({ syncBrokerSession: vi.fn() }))

const posts: { url: string; body: FormData | string }[] = []

/** The server, with details saved for these brokers. The code 000000 is refused. */
function serve(brokers: string[] = []) {
  posts.length = 0

  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200 })
      if (url === '/auth/csrf-token') return json({ csrf_token: 'tok' })
      if (url === '/auth/broker/saved') return json({ status: 'success', brokers, last: null })
      if (init?.method === 'POST') posts.push({ url, body: init.body as FormData | string })
      if (url === '/auth/broker/login') return json({ status: 'success', url: '/angel/callback' })
      if (url === '/auth/broker/saved/forget') {
        brokers = []
        return json({ status: 'success' })
      }
      if (url.endsWith('/callback')) {
        const refused = (init?.body as FormData).get('totp') === '000000'
        return json(refused ? { status: 'error', message: 'Wrong code' } : { status: 'success' })
      }
      return new Response('{}', { status: 404 })
    })
  )
}

function show(broker = 'angel') {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[`/broker/${broker}/totp`]}>
        <Routes>
          <Route path="/broker/:broker/totp" element={<BrokerTOTP />} />
          <Route path="/dashboard" element={<p>Dashboard</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  )
  return userEvent.setup()
}

async function signIn() {
  const user = show()
  await screen.findByRole('button', { name: /authenticate/i })
  for (const input of screen.getAllByRole('textbox')) await user.type(input, '123456')
  const password = document.querySelector<HTMLInputElement>('input[type="password"]')
  if (password) await user.type(password, '1234')
  await user.click(screen.getByRole('button', { name: /authenticate/i }))
}

beforeEach(() => serve())

afterEach(() => {
  vi.unstubAllGlobals()
  vi.mocked(syncBrokerSession).mockReset()
})

describe('BrokerTOTP after the broker accepts the sign-in', () => {
  it('goes to the dashboard once the session is loaded', async () => {
    vi.mocked(syncBrokerSession).mockResolvedValue(true)
    await signIn()
    expect(await screen.findByText('Dashboard')).toBeInTheDocument()
  })

  it('stays and says to reload when the session could not be loaded', async () => {
    vi.mocked(syncBrokerSession).mockResolvedValue(false)
    await signIn()
    expect(await screen.findByText(/could not load the session/i)).toBeInTheDocument()
    await waitFor(() => expect(syncBrokerSession).toHaveBeenCalled())
    expect(screen.queryByText('Dashboard')).not.toBeInTheDocument()
  })
})

describe('BrokerTOTP with details that stay the same', () => {
  const callback = () => {
    const sent = posts.find(({ url }) => url === '/kotak/callback')?.body as FormData
    return Object.fromEntries([...sent.entries()].filter(([name]) => name !== 'csrf_token'))
  }

  it('asks only for the code once they are saved, and starts the login itself', async () => {
    serve(['kotak'])
    vi.mocked(syncBrokerSession).mockResolvedValue(true)
    const user = show('kotak')
    await user.type(await screen.findByLabelText('TOTP Code'), '123456')
    expect(screen.queryByLabelText('MPIN')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /authenticate/i }))
    expect(await screen.findByText('Dashboard')).toBeInTheDocument()
    expect(posts.map(({ url }) => url)).toEqual(['/auth/broker/login', '/kotak/callback'])
    expect(callback()).toEqual({ use_saved: '1', totp: '123456' })
  })

  it('saves them only when the trader ticks it', async () => {
    vi.mocked(syncBrokerSession).mockResolvedValue(true)
    const user = show('kotak')
    await user.type(await screen.findByLabelText('Mobile Number'), '9000000001')
    await user.type(screen.getByLabelText('MPIN'), '112233')
    await user.type(screen.getByLabelText('TOTP Code'), '123456')
    expect(screen.getByRole('checkbox')).not.toBeChecked()
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: /authenticate/i }))
    expect(await screen.findByText('Dashboard')).toBeInTheDocument()
    expect(callback()).toMatchObject({ remember: '1', mobile: '+919000000001' })
  })

  it('says why a code was refused and clears it', async () => {
    serve(['kotak'])
    const user = show('kotak')
    await user.type(await screen.findByLabelText('TOTP Code'), '000000')
    await user.click(screen.getByRole('button', { name: /authenticate/i }))
    expect(await screen.findByText('Wrong code')).toBeInTheDocument()
    expect(screen.getByLabelText('TOTP Code')).toHaveValue('')
  })

  it('shows every field again after they are forgotten', async () => {
    serve(['kotak'])
    const user = show('kotak')
    await user.click(await screen.findByRole('button', { name: 'Forget saved details' }))
    expect(await screen.findByLabelText('MPIN')).toBeInTheDocument()
  })

  it('lets the trader type other details without forgetting the saved ones', async () => {
    serve(['kotak'])
    const user = show('kotak')
    await user.click(await screen.findByRole('button', { name: 'Use other details' }))
    expect(screen.getByLabelText('MPIN')).toBeInTheDocument()
    expect(posts).toEqual([])
  })
})
