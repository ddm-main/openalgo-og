import { Link } from 'react-router'
import type { SavedSetup, SetupKind, SetupRecord, SetupSettings } from '@/api/trade-setups'
import { BOOK_TABLE, PIN_BODY, PIN_END, PIN_HEAD } from '@/components/books-a/bookStyles'
import { shortDayText } from '@/components/stock-trading/dates'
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

/** What a strategy made in one place: how often it won, then the money. */
function Made({
  found,
}: {
  found: { trades: number; wins: number; net: number } | null | undefined
}) {
  if (!found) return MISSING
  if (found.trades === 0) return <span className="text-text-2">No trades</span>
  return (
    <span className="font-mono">
      {Math.round((found.wins / found.trades) * 100)}% <Money value={found.net} />
      <span className="text-text-2 block text-xs">
        {found.wins} of {found.trades} won
      </span>
    </span>
  )
}

/** Every saved strategy with what it has made so far. */
export function StrategyTable({
  kind,
  setups,
  settings,
  records,
  unsaved,
  onConfigure,
}: {
  kind: SetupKind
  setups: SavedSetup[]
  settings: SetupSettings
  /** By strategy id; undefined until they are read. */
  records: Record<string, SetupRecord> | undefined
  /** The strategies with changes that are not saved. */
  unsaved: ReadonlySet<number>
  onConfigure: (id: number) => void
}) {
  const base = kind === 'option' ? '/option-trading' : '/stock-trading'
  return (
    <Table className={cn(BOOK_TABLE, '[&_tbody_td]:py-2')} aria-label="Strategies">
      <TableHeader>
        <TableRow>
          <TableHead>Strategy</TableHead>
          <TableHead>Running</TableHead>
          <TableHead className="text-right">Past test</TableHead>
          <TableHead className="text-right">Sandbox</TableHead>
          <TableHead className="text-right">Live</TableHead>
          <TableHead className={cn('w-28 sm:w-56', PIN_END, PIN_HEAD)}>
            <span className="sr-only">Configure, test or run</span>
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {setups.map((setup) => {
          const record = records?.[setup.id]
          const test = record?.test
          return (
            <TableRow key={setup.id}>
              <TableCell className="min-w-56 font-medium whitespace-normal max-sm:max-w-56">
                {setup.name}
                <span className="text-text-2 block text-xs font-normal">
                  {signalOf(setup.config, settings.rules)}
                  {unsaved.has(setup.id) ? '. Changes not saved' : null}
                </span>
                {/* A phone has no room beside the buttons for the column of its own. */}
                {test ? (
                  <span aria-hidden className="mt-1 block text-xs font-normal sm:hidden">
                    Past test: <Made found={test} />
                  </span>
                ) : null}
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
                <Made found={test} />
                {test ? (
                  <Link
                    to={`${base}/past-tests?test=${test.id}`}
                    className="text-text-2 hover:text-foreground block text-xs underline-offset-2 hover:underline"
                  >
                    {shortDayText(test.from)} to {shortDayText(test.to)}
                    {test.changed ? ', before your changes' : null}
                  </Link>
                ) : null}
              </TableCell>
              <TableCell className="text-right">
                <Made found={record?.sandbox} />
              </TableCell>
              <TableCell className="text-right">
                <Made found={record?.live} />
              </TableCell>
              <TableCell className={cn('w-28 sm:w-56', PIN_END, PIN_BODY)}>
                <span className="flex justify-end gap-2 max-sm:flex-col">
                  <Button
                    variant="outline"
                    size="sm"
                    aria-label={`Configure ${setup.name}`}
                    onClick={() => onConfigure(setup.id)}
                  >
                    Configure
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
