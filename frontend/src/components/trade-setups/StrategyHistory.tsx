import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import {
  type SetupConfig,
  type SetupKind,
  type SetupSettings,
  type SetupVersion,
  tradeSetupsApi,
  versionsKey,
} from '@/api/trade-setups'
import { shortDayText } from '@/components/stock-trading/dates'
import { Money } from '@/components/stock-trading/FigureBand'
import { Loading, Problem } from '@/components/stock-trading/Section'
import { dayTimeText } from '@/components/trade-desk/format'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { INSET, RULE_LINE } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { changesOf } from './strategyChanges'

/** What a version made in one place, or that it was not used there. */
function Made({
  where,
  found,
}: {
  where: string
  found: { trades: number; wins: number; net: number } | null
}) {
  return (
    <div>
      <dt className="text-text-2 text-xs">{where}</dt>
      <dd className="font-mono text-sm">
        {found === null ? (
          <span className="text-text-2 font-sans">Not used</span>
        ) : found.trades === 0 ? (
          <span className="text-text-2 font-sans">No trades</span>
        ) : (
          <>
            <Money value={found.net} />, {found.wins} of {found.trades} won
          </>
        )}
      </dd>
    </div>
  )
}

function Version({
  kind,
  settings,
  version,
  older,
  current,
  onUse,
}: {
  kind: SetupKind
  settings: SetupSettings
  version: SetupVersion
  older: SetupVersion | undefined
  current: boolean
  onUse: (config: SetupConfig) => void
}) {
  const changes = older ? changesOf(settings, older.config, version.config) : []
  const when = dayTimeText(version.saved_at)
  const base = kind === 'option' ? '/option-trading' : '/stock-trading'
  return (
    <li className={cn('border-b py-3', RULE_LINE, INSET)}>
      <div className="flex min-h-8 flex-wrap items-center gap-x-3 gap-y-2">
        <h3 className="text-sm font-semibold">{when}</h3>
        {current ? <Badge variant="outline">In use</Badge> : null}
        {current ? null : (
          <Button
            variant="outline"
            size="sm"
            className="ml-auto"
            aria-label={`Use the version of ${when}`}
            onClick={() => onUse(version.config)}
          >
            Use this version
          </Button>
        )}
      </div>
      {changes.length > 0 ? (
        <ul className="mt-1 space-y-1 text-sm" aria-label={`Changed on ${when}`}>
          {changes.map((change) => (
            <li key={change.what}>
              {change.what}: <span className="text-text-2">{change.from}</span> to{' '}
              <span className="font-medium">{change.to}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-text-2 mt-1 text-sm">
          {older ? 'Only settings that were not in use changed.' : 'The first version kept.'}
        </p>
      )}
      <dl className="mt-2 flex flex-wrap gap-x-10 gap-y-2">
        <Made where="Past test" found={version.test} />
        <Made where="Sandbox" found={version.sandbox} />
        <Made where="Live" found={version.live} />
      </dl>
      {version.test ? (
        <Link
          to={`${base}/past-tests?test=${version.test.id}`}
          className="text-text-2 hover:text-foreground text-xs underline-offset-2 hover:underline"
        >
          Past test of {shortDayText(version.test.from)} to {shortDayText(version.test.to)}
        </Link>
      ) : null}
    </li>
  )
}

/** Every version of a strategy: what changed, and what each one made. */
export function StrategyHistory({
  kind,
  setupId,
  settings,
  onUse,
}: {
  kind: SetupKind
  setupId: number
  settings: SetupSettings
  onUse: (config: SetupConfig) => void
}) {
  const query = useQuery({
    queryKey: versionsKey(setupId),
    queryFn: () => tradeSetupsApi.versions(setupId),
  })
  if (query.isError) {
    return (
      <Problem>{wordsOf(query.error, 'The history could not be loaded. Reload the page.')}</Problem>
    )
  }
  if (!query.data) return <Loading>Loading the history</Loading>
  return (
    <ul aria-label="Versions">
      {query.data.map((version, at) => (
        <Version
          key={version.id}
          kind={kind}
          settings={settings}
          version={version}
          older={query.data[at + 1]}
          current={at === 0}
          onUse={onUse}
        />
      ))}
    </ul>
  )
}
