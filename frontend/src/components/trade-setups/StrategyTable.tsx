import { Link } from 'react-router'
import type { SavedSetup, SetupKind, SetupRecord, SetupSettings } from '@/api/trade-setups'
import { BOOK_TABLE, PIN_BODY, PIN_END, PIN_HEAD } from '@/components/books-a/bookStyles'
import { Money } from '@/components/stock-trading/FigureBand'
import { ModeBadge } from '@/components/trade-desk/ModeBadge'
import { Button } from '@/components/ui/button'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { MISSING } from '@/lib/classes'
import { cn } from '@/lib/utils'
import { signalOf } from './setupDraft'

/** What a strategy made today, in each mode it traded in. */
function Today({ today }: { today: SetupRecord['today'] }) {
  const made = (['sandbox', 'live'] as const).flatMap((mode) => {
    const found = today[mode]
    return found ? [{ mode, ...found }] : []
  })
  if (made.length === 0) return <span className="text-text-2">No trades</span>
  return made.map(({ mode, net, wins, trades }) => (
    <span key={mode} className="block font-mono">
      <Money value={net} />
      <span className="text-text-2 block text-xs">
        {wins} of {trades} won{mode === 'live' ? ', Live' : null}
      </span>
    </span>
  ))
}

/** Every saved strategy with what it made today. */
export function StrategyTable({
  kind,
  setups,
  settings,
  records,
  unsaved,
  onConfigure,
  onImprove,
}: {
  kind: SetupKind
  setups: SavedSetup[]
  settings: SetupSettings
  /** By strategy id; undefined until they are read. */
  records: Record<string, SetupRecord> | undefined
  /** The strategies with changes that are not saved. */
  unsaved: ReadonlySet<number>
  onConfigure: (id: number) => void
  onImprove: (id: number) => void
}) {
  const base = kind === 'option' ? '/option-trading' : '/stock-trading'
  return (
    <Table className={cn(BOOK_TABLE, '[&_tbody_td]:py-2')} aria-label="Strategies">
      <TableHeader>
        <TableRow>
          <TableHead>Strategy</TableHead>
          <TableHead>Running</TableHead>
          <TableHead className="text-right">Today</TableHead>
          <TableHead className={cn('w-28 sm:w-72', PIN_END, PIN_HEAD)}>
            <span className="sr-only">Configure, improve, test or run</span>
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {setups.map((setup) => {
          const record = records?.[setup.id]
          return (
            <TableRow key={setup.id}>
              <TableCell className="min-w-56 font-medium whitespace-normal max-sm:max-w-56">
                {setup.name}
                <span className="text-text-2 block text-xs font-normal">
                  {signalOf(setup.config, settings.rules)}
                  {unsaved.has(setup.id) ? '. Changes not saved' : null}
                </span>
              </TableCell>
              <TableCell>
                {record?.running?.length ? (
                  <span className="flex gap-1">
                    {record.running.map((mode) => (
                      <ModeBadge key={mode} mode={mode} />
                    ))}
                  </span>
                ) : (
                  <span className="text-text-2">Not running</span>
                )}
              </TableCell>
              <TableCell className="text-right">
                {record ? <Today today={record.today} /> : MISSING}
              </TableCell>
              <TableCell className={cn('w-28 sm:w-72', PIN_END, PIN_BODY)}>
                <span className="flex justify-end gap-2 max-sm:flex-col">
                  <Button
                    variant="outline"
                    size="sm"
                    aria-label={`Configure ${setup.name}`}
                    onClick={() => onConfigure(setup.id)}
                  >
                    Configure
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    aria-label={`Improve ${setup.name}`}
                    onClick={() => onImprove(setup.id)}
                  >
                    Improve
                  </Button>
                  <Button asChild variant="outline" size="sm">
                    <Link
                      to={`${base}/past-tests?new=${setup.id}&kind=${kind}`}
                      aria-label={`Test ${setup.name}`}
                    >
                      Test
                    </Link>
                  </Button>
                  <Button asChild variant="outline" size="sm">
                    <Link to={`${base}/run?start=${setup.id}`} aria-label={`Run ${setup.name}`}>
                      Run
                    </Link>
                  </Button>
                </span>
              </TableCell>
            </TableRow>
          )
        })}
      </TableBody>
    </Table>
  )
}
