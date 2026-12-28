import type { DeskRun } from '@/api/trade-desk'
import { BOOK_TABLE, PIN_BODY, PIN_END, PIN_HEAD, signTone } from '@/components/books-a/bookStyles'
import { Section } from '@/components/stock-trading/Section'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { cn } from '@/lib/utils'
import { priceText } from './format'
import { ModeBadge } from './ModeBadge'
import { StopStrategy } from './StopStrategy'
import { DAY_ENDS } from './words'

function stateOf(run: DeskRun): string {
  if (run.status !== 'on') return 'Stopping and closing its trades'
  if (run.ended) return `No more trades today: ${DAY_ENDS[run.ended] ?? run.ended}`
  return run.note || 'Watching for signals'
}

export function RunningSetups({ runs }: { runs: DeskRun[] }) {
  return (
    <Section title="Running strategies">
      <Table className={BOOK_TABLE} aria-label="Running strategies">
        <TableHeader>
          <TableRow>
            <TableHead>Strategy</TableHead>
            <TableHead>Mode</TableHead>
            <TableHead className="text-right">Trades today</TableHead>
            <TableHead className="text-right">Stop losses hit</TableHead>
            <TableHead className="text-right">Today after charges (₹)</TableHead>
            <TableHead>Now</TableHead>
            <TableHead className={cn('w-20', PIN_END, PIN_HEAD)}>
              <span className="sr-only">Stop</span>
            </TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {runs.map((run) => (
            <TableRow key={run.id}>
              <TableCell className="font-medium">{run.name}</TableCell>
              <TableCell>
                <ModeBadge mode={run.mode} />
              </TableCell>
              <TableCell className="text-right font-mono">{run.trades}</TableCell>
              <TableCell className="text-right font-mono">{run.stops}</TableCell>
              <TableCell className={cn('text-right font-mono', signTone(run.money))}>
                {priceText(run.money)}
              </TableCell>
              <TableCell className="min-w-44 whitespace-normal">{stateOf(run)}</TableCell>
              <TableCell className={cn('w-20 text-right', PIN_END, PIN_BODY)}>
                <StopStrategy run={run} />
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </Section>
  )
}
