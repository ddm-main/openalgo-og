import type { PastTest } from '@/api/trade-setups'
import { BOOK_TABLE } from '@/components/books-a/bookStyles'
import { shortDayText } from '@/components/stock-trading/dates'
import { Money, Won } from '@/components/stock-trading/FigureBand'
import { dayTimeText } from '@/components/trade-desk/format'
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

const ENDED: Partial<Record<PastTest['status'], string>> = {
  failed: 'Did not finish',
  stopped: 'Stopped',
}

export function namesOf({ request }: PastTest): string {
  const names = request.setups.map((setup) => setup.name).join(', ')
  return request.compare ? `Every entry rule for ${names}` : names
}

/** Every finished test, the newest first, with what it found. */
export function TestTable({
  tests,
  chosenId,
  onChoose,
}: {
  tests: PastTest[]
  chosenId: number | null
  onChoose: (id: number) => void
}) {
  return (
    <div className="max-h-80 overflow-y-auto">
      <Table className={BOOK_TABLE} aria-label="Past tests">
        <TableHeader>
          <TableRow>
            <TableHead>Strategies</TableHead>
            <TableHead>Days tested</TableHead>
            <TableHead className="text-right">Trades won</TableHead>
            <TableHead className="text-right">Profit after charges</TableHead>
            <TableHead>Run on</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {tests.map((test) => {
            const { summary } = test
            const all = summary?.all
            return (
              <TableRow key={test.id} className={cn(test.id === chosenId && 'bg-raised')}>
                <TableCell className="min-w-56 whitespace-normal">
                  <button
                    type="button"
                    aria-pressed={test.id === chosenId}
                    className="focus-visible:outline-ring rounded-sm text-left font-medium underline-offset-2 hover:underline focus-visible:outline-2"
                    onClick={() => onChoose(test.id)}
                  >
                    {namesOf(test)}
                  </button>
                  {ENDED[test.status] ? (
                    <span className="text-text-2 block text-xs">{ENDED[test.status]}</span>
                  ) : null}
                </TableCell>
                <TableCell className="whitespace-nowrap">
                  {summary
                    ? `${shortDayText(summary.from)} to ${shortDayText(summary.to)} (${summary.days})`
                    : `Asked for ${test.request.days}`}
                </TableCell>
                <TableCell className="text-right font-mono whitespace-nowrap">
                  {all ? <Won wins={all.wins} trades={all.trades} /> : MISSING}
                </TableCell>
                <TableCell className="text-right font-mono">
                  <Money value={all?.net} />
                </TableCell>
                <TableCell className="whitespace-nowrap">{dayTimeText(test.started_at)}</TableCell>
              </TableRow>
            )
          })}
        </TableBody>
      </Table>
    </div>
  )
}
