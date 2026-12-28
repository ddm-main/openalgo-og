import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ComponentProps } from 'react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { navGroups } from '@/config/navigation'
import { useAuthStore } from '@/stores/authStore'
import { useBrokerStore } from '@/stores/brokerStore'
import { useNavSectionStore } from '@/stores/navSectionStore'
import { useSessionStore } from '@/stores/sessionStore'
import { useThemeStore } from '@/stores/themeStore'
import { showToast } from '@/utils/toast'
import { AppChrome } from './AppChrome'

vi.mock('@/utils/toast', () => ({
  showToast: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
}))

const realToggleAppMode = useThemeStore.getState().toggleAppMode

/** The server's /auth/app-info reply; any other request is a route it does not serve. */
function stubServer(version = '2.0.4.2') {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    if (String(input) === '/auth/app-info') {
      return new Response(JSON.stringify({ status: 'success', version }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    }
    return new Response(JSON.stringify({ status: 'error' }), { status: 404 })
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

function appInfoRequests(fetchMock: ReturnType<typeof stubServer>) {
  return fetchMock.mock.calls.filter(([input]) => String(input) === '/auth/app-info')
}

function setBroker() {
  useBrokerStore.setState({
    capabilities: { broker_name: 'fixture', broker_type: 'IN_stock', supported_exchanges: [] },
    isLoaded: true,
  })
}

function renderChrome(
  pathname: string,
  props: Partial<ComponentProps<typeof AppChrome>> = {},
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
) {
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[pathname]}>
        <AppChrome {...props}>
          <p>page body</p>
        </AppChrome>
      </MemoryRouter>
    </QueryClientProvider>
  )
}

function rail() {
  return screen.getByRole('navigation', { name: 'Main' })
}

beforeEach(() => {
  stubServer()
  useThemeStore.setState({ nav: 'rail', railExpanded: null })
  useNavSectionStore.setState({ openSection: null })
  useAuthStore.setState({
    isAuthenticated: true,
    user: { username: 'trader', broker: 'zerodha', isLoggedIn: true, loginTime: null },
  })
  useSessionStore.setState({ activeSessionCount: 3 })
  setBroker()
})

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.clearAllMocks()
  useThemeStore.setState({
    nav: 'rail',
    railExpanded: null,
    appMode: 'live',
    toggleAppMode: realToggleAppMode,
  })
  useAuthStore.setState({ user: null, isAuthenticated: false })
  useSessionStore.setState({ activeSessionCount: 0 })
  useBrokerStore.setState({ capabilities: null, isLoaded: false })
})

describe('AppChrome navigation style', () => {
  it('draws the side rail and no row of tabs in the rail style', () => {
    renderChrome('/dashboard')

    expect(rail()).toBeInTheDocument()
    expect(screen.getByRole('banner')).toHaveAttribute('data-testid', 'navbar-row')
    expect(screen.queryByRole('button', { name: 'More' })).not.toBeInTheDocument()
    expect(screen.getByText('page body')).toBeInTheDocument()
  })

  it('draws the classic navbar row and no rail in the top bar style', () => {
    useThemeStore.setState({ nav: 'top' })
    const { container } = renderChrome('/dashboard')

    expect(screen.queryByRole('button', { name: 'Expand navigation' })).not.toBeInTheDocument()
    const row = container.querySelector('[data-testid="navbar-row"]') as HTMLElement
    expect(row).toBeInTheDocument()
    expect(within(row).getByRole('button', { name: 'More' })).toBeInTheDocument()
    expect(within(row).getByRole('link', { name: 'Dashboard' })).toHaveAttribute(
      'aria-current',
      'page'
    )
    expect(screen.getByText('page body')).toBeInTheDocument()
  })
})

describe('AppChrome side rail', () => {
  const sections = navGroups.filter((group) => group.items.length > 1)

  function openRail(pathname: string) {
    useThemeStore.setState({ railExpanded: true })
    renderChrome(pathname)
  }

  function section(name: string) {
    return within(rail()).getByRole('button', { name })
  }

  function railLinks() {
    return within(rail())
      .getAllByRole('link')
      .map((link) => link.getAttribute('href'))
  }

  it('starts with only the main sections, Dashboard and Tools', () => {
    openRail('/dashboard')

    expect(sections.map((group) => group.label)).toEqual([
      'Books',
      'Terminals',
      'Stock Trading',
      'Option Trading',
      'Automate',
      'Data',
      'System',
    ])
    for (const { label } of sections) {
      expect(section(label), label).toHaveAttribute('aria-expanded', 'false')
    }
    // The logo leads to the dashboard too.
    expect(railLinks()).toEqual(['/dashboard', '/dashboard', '/tools'])
  })

  it('lists every page of a section on a click, and closes the section open before', async () => {
    const user = userEvent.setup()
    openRail('/dashboard')

    for (const { label, items } of sections) {
      await user.click(section(label))
      const pages = within(within(rail()).getByRole('list', { name: label })).getAllByRole('link')
      expect(pages.map((link) => link.getAttribute('href'))).toEqual(items.map((i) => i.href))
      expect(railLinks()).toHaveLength(items.length + 3)
    }
  })

  it('closes a section on a second click', async () => {
    const user = userEvent.setup()
    openRail('/dashboard')

    await user.click(section('Books'))
    expect(within(rail()).getByRole('link', { name: 'Holdings' })).toBeInTheDocument()
    await user.click(section('Books'))
    expect(within(rail()).queryByRole('link', { name: 'Holdings' })).not.toBeInTheDocument()
  })

  it('keeps the section open on the way to its page, and closes it for the dashboard', async () => {
    const user = userEvent.setup()
    openRail('/dashboard')

    await user.click(section('Books'))
    await user.click(within(rail()).getByRole('link', { name: 'Positions' }))
    expect(section('Books')).toHaveAttribute('aria-expanded', 'true')
    await user.click(within(rail()).getByRole('link', { name: 'Dashboard' }))
    expect(section('Books')).toHaveAttribute('aria-expanded', 'false')
  })

  it('draws a closed section as the current place when it holds the page', () => {
    openRail('/positions')

    expect(section('Books')).toHaveClass('bg-pressed')
    expect(section('Books')).toHaveAttribute('aria-expanded', 'false')
    expect(section('System')).not.toHaveClass('bg-pressed')
  })

  it('marks only the current page as current', async () => {
    const user = userEvent.setup()
    openRail('/positions')
    await user.click(section('Books'))

    const current = within(rail())
      .getAllByRole('link')
      .filter((link) => link.getAttribute('aria-current') === 'page')
    expect(current).toEqual([within(rail()).getByRole('link', { name: 'Positions' })])
    expect(section('Books')).not.toHaveClass('bg-pressed')
  })

  it('draws a sub-page under its parent without calling the parent the current page', async () => {
    const user = userEvent.setup()
    openRail('/logs/live')
    await user.click(section('System'))

    const logs = within(rail()).getByRole('link', { name: 'Logs' })
    expect(logs).not.toHaveAttribute('aria-current')
    expect(logs).toHaveClass('bg-pressed')
    expect(screen.getByRole('banner')).toHaveTextContent('Logs/Live Trading Logs')
  })

  it('shows one icon for each section when folded, with its pages in a menu', async () => {
    const user = userEvent.setup()
    useThemeStore.setState({ railExpanded: false })
    renderChrome('/dashboard')

    expect(railLinks()).toEqual(['/dashboard', '/dashboard', '/tools'])
    await user.click(section('Stock Trading'))
    const menu = await screen.findByRole('menu', { name: 'Stock Trading' })
    expect(within(menu).getByRole('menuitem', { name: 'Strategies' })).toHaveAttribute(
      'href',
      '/stock-trading/strategies'
    )
  })

  it('starts folded below 1280 and opens on the toggle', async () => {
    const user = userEvent.setup()
    renderChrome('/dashboard')

    expect(rail()).toHaveAttribute('data-state', 'collapsed')
    await user.click(screen.getByRole('button', { name: 'Expand navigation' }))
    expect(rail()).toHaveAttribute('data-state', 'expanded')
    expect(screen.getByRole('button', { name: 'Collapse navigation' })).toBeInTheDocument()
  })

  it('keeps the fold the trader chose when the frame is drawn again', async () => {
    const user = userEvent.setup()
    const first = renderChrome('/dashboard')
    await user.click(screen.getByRole('button', { name: 'Expand navigation' }))
    await user.click(screen.getByRole('button', { name: 'Collapse navigation' }))
    await user.click(screen.getByRole('button', { name: 'Expand navigation' }))
    first.unmount()

    // A reload, or a page that draws its own frame, draws a new one.
    renderChrome('/positions')
    expect(rail()).toHaveAttribute('data-state', 'expanded')
  })

  it('opens the rail on a page that starts it folded once the trader has opened it', async () => {
    const user = userEvent.setup()
    const first = renderChrome('/dashboard')
    await user.click(screen.getByRole('button', { name: 'Expand navigation' }))
    first.unmount()

    renderChrome('/agent', { fill: true, railCollapsed: true })
    expect(rail()).toHaveAttribute('data-state', 'expanded')
  })
})

describe('AppChrome on phones', () => {
  it('opens the menu sheet, and a section in it, from the bottom bar Menu button', async () => {
    const user = userEvent.setup()
    renderChrome('/orderbook')

    await user.click(screen.getByRole('button', { name: 'Menu' }))

    const sheet = await screen.findByRole('dialog', { name: 'Navigation Menu' })
    expect(within(sheet).queryByRole('link', { name: 'Tradebook' })).not.toBeInTheDocument()
    await user.click(within(sheet).getByRole('button', { name: 'Books' }))
    // Tradebook is not in the bottom bar, so it is reached from here.
    expect(within(sheet).getByRole('link', { name: 'Tradebook' })).toHaveAttribute(
      'href',
      '/tradebook'
    )
    expect(within(sheet).getByRole('link', { name: 'Orderbook' })).toHaveAttribute(
      'aria-current',
      'page'
    )
    expect(within(sheet).getByRole('button', { name: 'Switch to Analyze mode' })).toBeEnabled()
  })

  it('starts on Close, so a key pressed as the sheet opens cannot switch the mode', async () => {
    const user = userEvent.setup()
    renderChrome('/orderbook')

    await user.click(screen.getByRole('button', { name: 'Menu' }))

    const sheet = await screen.findByRole('dialog', { name: 'Navigation Menu' })
    await waitFor(() => expect(within(sheet).getByRole('button', { name: 'Close' })).toHaveFocus())
    expect(within(sheet).getByRole('button', { name: 'Switch to Analyze mode' })).not.toHaveFocus()
  })
})

describe('AppChrome phone sheet mode switch', () => {
  async function openSheet() {
    const user = userEvent.setup()
    renderChrome('/orderbook')
    await user.click(screen.getByRole('button', { name: 'Menu' }))
    return screen.findByRole('dialog', { name: 'Navigation Menu' })
  }

  it('confirms the switch into Analyze mode and warns 2 seconds later', async () => {
    const toggleAppMode = vi.fn(async () => {
      useThemeStore.setState({ appMode: 'analyzer' })
      return { success: true }
    })
    useThemeStore.setState({ toggleAppMode })
    const sheet = await openSheet()

    vi.useFakeTimers()
    fireEvent.click(within(sheet).getByRole('button', { name: 'Switch to Analyze mode' }))
    await act(async () => {
      await Promise.resolve()
    })

    expect(toggleAppMode).toHaveBeenCalledTimes(1)
    expect(showToast.success).toHaveBeenCalledWith('Switched to Analyze mode')
    act(() => {
      vi.advanceTimersByTime(1999)
    })
    expect(showToast.warning).not.toHaveBeenCalled()
    act(() => {
      vi.advanceTimersByTime(1)
    })
    expect(showToast.warning).toHaveBeenCalledWith(
      'Analyzer (Sandbox) mode is for testing purposes only',
      undefined,
      { duration: 10000 }
    )
    expect(showToast.error).not.toHaveBeenCalled()
  })

  it.each([
    ['the reason the store gives', 'Could not reach the server', 'Could not reach the server'],
    ['the fallback words when the store gives none', undefined, 'Failed to toggle mode'],
  ])('shows %s when the switch fails', async (_case, message, shown) => {
    useThemeStore.setState({ toggleAppMode: vi.fn(async () => ({ success: false, message })) })
    const sheet = await openSheet()

    fireEvent.click(within(sheet).getByRole('button', { name: 'Switch to Analyze mode' }))

    await waitFor(() => expect(showToast.error).toHaveBeenCalledWith(shown))
    expect(showToast.success).not.toHaveBeenCalled()
    expect(showToast.warning).not.toHaveBeenCalled()
  })
})

describe('AppChrome status strip', () => {
  it('shows the broker, sessions, version and copyright', async () => {
    const fetchMock = stubServer('2.0.4.2')
    renderChrome('/dashboard')

    const strip = screen.getByRole('contentinfo')
    expect(within(strip).getByText('zerodha')).toBeInTheDocument()
    expect(within(strip).getByText('3 sessions')).toBeInTheDocument()
    expect(await within(strip).findByText('v2.0.4.2')).toBeInTheDocument()
    expect(within(strip).getByText('Copyright 2026')).toBeInTheDocument()
    expect(appInfoRequests(fetchMock)).toHaveLength(1)
  })

  it('takes the version from /auth/app-info', async () => {
    const fetchMock = stubServer('2.0.4.2')
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    renderChrome('/dashboard', {}, client)

    const strip = screen.getByRole('contentinfo')
    expect(await within(strip).findByText('v2.0.4.2')).toBeInTheDocument()
    expect(appInfoRequests(fetchMock)).toEqual([['/auth/app-info']])
  })

  it('sends no app-info request and shows no version in a full-screen page frame', async () => {
    const fetchMock = stubServer('2.0.4.2')
    renderChrome('/agent', { fill: true })

    const strip = screen.getByRole('contentinfo')
    expect(within(strip).getByText('zerodha')).toBeInTheDocument()
    await act(async () => {
      await Promise.resolve()
    })
    expect(appInfoRequests(fetchMock)).toHaveLength(0)
    expect(within(strip).queryByText(/^v\d/)).not.toBeInTheDocument()
  })
})
