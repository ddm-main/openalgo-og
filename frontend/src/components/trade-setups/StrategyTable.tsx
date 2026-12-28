import type { DeskRun } from '@/api/trade-desk'
import type { SavedSetup, SetupKind, SetupRecord, SetupSettings } from '@/api/trade-setups'
import { BOOK_TABLE, PIN_BODY, PIN_END, PIN_HEAD } from '@/components/books-a/bookStyles'
import { Money } from '@/components/stock-trading/FigureBand'
import { ModeBadge } from '@/components/trade-desk/ModeBadge'
import { StopStrategy } from '@/components/trade-desk/StopStrategy'
import { DAY_ENDS } from '@/components/trade-desk/words'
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
import { HOLDS, holdOf } from './strategyHold'

/** A saved strategy with what its kind can be set to. */
export interface Strategy {
  kind: SetupKind
  setup: SavedSetup
  settings: SetupSettings
}

/** What a strategy made, with Sandbox and Live apart. */
function Made({ made }: { made: Pick<SetupRecord, 'sandbox' | 'live'> }) {
  const modes = (['sandbox', 'live'] as const).flatMap((mode) => {
    const found = made[mode]
    return found ? [{ mode, ...found }] : []
  })
  if (modes.length === 0) return <span className="text-text-2">No trades</span>
  return modes.map(({ mode, net, wins, trades }) => (
    <span key={mode} className="block font-mono">
      <Money value={net} />
      <span className="text-text-2 block text-xs">
        {wins} of {trades} won{mode === 'live' ? ', Live' : null}
      </span>
    </span>
  ))
}

/** Why a running strategy is not trading, or nothing while it is. */
export function stateOf(run: DeskRun): string {
  if (run.status !== 'on') return 'Stopping and closing its trades'
  if (run.ended) return `No more trades today: ${DAY_ENDS[run.ended] ?? run.ended}`
  return run.note
}

export function Running({ runs }: { runs: DeskRun[] }) {
  if (runs.length === 0) return <span className="text-text-2">Off</span>
  return runs.map((run) => (
    <span key={run.id} className="block">
      <ModeBadge mode={run.mode} />
      {stateOf(run) ? (
        <span className="text-text-2 block max-w-56 text-xs whitespace-normal">{stateOf(run)}</span>
      ) : null}
    </span>
  ))
}

/** Every saved strategy: what it holds, whether it runs, and what it made. */
export function StrategyTable({
  strategies,
  runs,
  records,
  unsaved,
  onOpen,
  onStart,
}: {
  strategies: Strategy[]
  runs: DeskRun[]
  /** By strategy id; undefined until they are read. */
  records: Record<string, SetupRecord> | undefined
  /** The strategies with changes that are not saved. */
  unsaved: ReadonlySet<number>
  onOpen: (id: number) => void
  onStart: (id: number) => void
}) {
  return (
    <Table className={cn(BOOK_TABLE, '[&_tbody_td]:py-2')} aria-label="Strategies">
      <TableHeader>
        <TableRow>
          <TableHead>Strategy</TableHead>
          <TableHead>Running</TableHead>
          <TableHead className="text-right">Today</TableHead>
          <TableHead className="text-right">All days</TableHead>
          <TableHead>Hold</TableHead>
          <TableHead className={cn('w-20', PIN_END, PIN_HEAD)}>
            <span className="sr-only">Start or stop</span>
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {strategies.map(({ kind, setup, settings }) => {
          const record = records?.[setup.id]
          const own = runs.filter((run) => run.setup_id === setup.id)
          return (
            <TableRow key={setup.id}>
              <TableCell className="min-w-32 whitespace-normal sm:min-w-44">
                <button
                  type="button"
                  className="focus-visible:outline-ring rounded-sm text-left font-medium underline-offset-2 hover:underline focus-visible:outline-2"
                  onClick={() => onOpen(setup.id)}
                >
                  {setup.name}
                </button>
                <span className="text-text-2 block text-xs max-sm:hidden">
                  {signalOf(setup.config, settings.rules)}
                </span>
                {unsaved.has(setup.id) ? (
                  <span className="text-text-2 block text-xs">Changes not saved</span>
                ) : null}
              </TableCell>
              <TableCell>
                <Running runs={own} />
              </TableCell>
              <TableCell className="text-right">
                {record ? <Made made={record.today} /> : MISSING}
              </TableCell>
              <TableCell className="text-right">
                {record ? <Made made={record} /> : MISSING}
              </TableCell>
              <TableCell className="whitespace-nowrap">
                {HOLDS[holdOf(kind, setup.config)]}
              </TableCell>
              <TableCell className={cn('w-20', PIN_END, PIN_BODY)}>
                <span className="flex flex-col items-end gap-2">
                  {own.map((run) => (
                    <StopStrategy key={run.id} run={run} named={own.length > 1} />
                  ))}
                  {own.length === 0 ? (
                    <Button
                      variant="outline"
                      size="sm"
                      aria-label={`Start ${setup.name}`}
                      onClick={() => onStart(setup.id)}
                    >
                      Start
                    </Button>
                  ) : null}
                </span>
              </TableCell>
            </TableRow>
          )
        })}
      </TableBody>
    </Table>
  )
}
