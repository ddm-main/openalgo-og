import { useQuery } from '@tanstack/react-query'
import { CircleAlert, CircleCheck } from 'lucide-react'
import { Link } from 'react-router'
import { DESK_KEY, type ReadyPart, tradeDeskApi } from '@/api/trade-desk'
import type { SetupKind } from '@/api/trade-setups'
import { INSET, RULE_LINE } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'

/** The broker is asked for a price each time, so not every few seconds. */
const LOOK_AGAIN_MS = 60_000

const STRATEGIES = { stock: '/stock-trading/strategies', option: '/option-trading/setups' }

/** Where each part is put right. */
function pathOf(name: ReadyPart['name'], section: 'stock' | 'option'): string | null {
  if (name === 'broker' || name === 'prices') return '/broker'
  if (name === 'ai') return '/agent/config/models'
  return name === 'strategies' ? STRATEGIES[section] : null
}

/** One line: ready for the market, or what is missing and where to put it right. */
export function ReadyLine({ kinds, section }: { kinds: SetupKind[]; section: 'stock' | 'option' }) {
  const { data, error } = useQuery({
    queryKey: [...DESK_KEY, 'ready', section],
    queryFn: () => tradeDeskApi.ready(kinds),
    refetchInterval: LOOK_AGAIN_MS,
  })
  const missing = data?.parts.filter((part) => !part.ok) ?? []
  const ready = data !== undefined && !error && data.closed === null && missing.length === 0
  return (
    <section
      aria-label="Ready for market"
      className={cn(
        'flex min-h-11 flex-wrap items-center gap-x-5 gap-y-1 border-b py-2 text-sm',
        RULE_LINE,
        INSET
      )}
    >
      {error ? (
        <span>
          {wordsOf(error, 'OpenAlgo could not check whether it is ready. Reload the page.')}
        </span>
      ) : !data ? (
        <span className="text-text-2">Checking whether everything is ready</span>
      ) : data.closed !== null ? (
        <span className="text-text-2">{data.closed}</span>
      ) : (
        <>
          <span className="flex items-center gap-2 font-medium">
            {ready ? (
              <CircleCheck aria-hidden className="text-success size-4" />
            ) : (
              <CircleAlert aria-hidden className="text-warning size-4" />
            )}
            {ready ? 'Ready for market' : 'Not ready'}
          </span>
          {(ready ? data.parts : missing).map((part) => {
            const path = ready ? null : pathOf(part.name, section)
            const words = `${part.label}: ${part.words}`
            return path ? (
              <Link key={part.name} to={path} className="underline underline-offset-2">
                {words}
              </Link>
            ) : (
              <span key={part.name} className={ready ? 'text-text-2' : undefined}>
                {words}
              </span>
            )
          })}
        </>
      )}
    </section>
  )
}
