import type { Desk } from '@/api/trade-desk'
import { BOOK_TABLE, PIN_BODY, PIN_END, PIN_HEAD } from '@/components/books-a/bookStyles'
import { Section } from '@/components/stock-trading/Section'
import { Button } from '@/components/ui/button'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { cn } from '@/lib/utils'

/** The saved strategies that trade nothing until they are started. */
export function NotRunning({
  setups,
  onStart,
}: {
  setups: Desk['setups']
  onStart: (id: number) => void
}) {
  return (
    <Section title="Not running" detail="These do not trade until you start them.">
      <Table className={BOOK_TABLE} aria-label="Not running">
        <TableHeader>
          <TableRow>
            <TableHead>Strategy</TableHead>
            <TableHead className={cn('w-20', PIN_END, PIN_HEAD)}>
              <span className="sr-only">Start</span>
            </TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {setups.map((setup) => (
            <TableRow key={setup.id}>
              <TableCell className="font-medium whitespace-normal">
                {setup.name}
                {setup.kind === 'swing' ? ' (swing)' : ''}
              </TableCell>
              <TableCell className={cn('w-20 text-right', PIN_END, PIN_BODY)}>
                <Button
                  variant="outline"
                  size="sm"
                  aria-label={`Start ${setup.name}`}
                  onClick={() => onStart(setup.id)}
                >
                  Start
                </Button>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </Section>
  )
}
