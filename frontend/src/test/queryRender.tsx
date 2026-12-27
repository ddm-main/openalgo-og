import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import type { ReactElement, ReactNode } from 'react'
import { BrowserRouter } from 'react-router'

/** Render a page that reads server state through TanStack Query, at an address when it reads one. */
export function renderWithQuery(ui: ReactElement, { route = '/' }: { route?: string } = {}) {
  window.history.replaceState(null, '', route)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>
      <BrowserRouter>{children}</BrowserRouter>
    </QueryClientProvider>
  )
  return render(ui, { wrapper })
}
