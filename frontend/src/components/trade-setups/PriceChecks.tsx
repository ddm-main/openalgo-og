import type { SetupKind, TestResult } from '@/api/trade-setups'
import { BOOK_TABLE } from '@/components/books-a/bookStyles'
import { Section } from '@/components/stock-trading/Section'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { INSET, MISSING } from '@/lib/classes'
import { cn } from '@/lib/utils'

const figure = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 2 })
const shortDate = new Intl.DateTimeFormat('en-IN', {
  day: 'numeric',
  month: 'short',
  timeZone: 'Asia/Kolkata',
})

const DIFFERS: Record<string, string> = {
  prices: 'No prices from your broker',
  high: 'Highest price',
  low: 'Lowest price',
  close: 'Closing price',
  minutes: 'Minutes with a trade',
  volume: 'Volume',
}

const CAUTIONS: Record<string, string> = {
  pe: 'Your P/E filter used your latest company file for every past day, so it knew figures that came out later.',
  spread:
    'Nobody keeps the prices buyers and sellers were asking, so your limit on the gap between them was not applied. Allow for it with a worse price on each order.',
  fno: "Your F&O filter used today's F&O list for every past day.",
}

const DAYS_LEFT_OUT: Record<string, string> = {
  expired: 'your broker no longer gives the prices of its expired options',
  no_file: "NSE's option file for it is not out",
}

type Checks = NonNullable<TestResult['checks']>

function notesOf(checks: Checks, cautions: string[]): string[] {
  const notes = [
    ...(checks.days_left_out ?? []).map(
      ({ date, why }) =>
        `${shortDate.format(new Date(date))} was left out, because ${DAYS_LEFT_OUT[why] ?? why}.`
    ),
    ...cautions.map((name) => CAUTIONS[name] ?? name),
  ]
  const missing = checks.no_prices_count ?? 0
  if (missing > 0) {
    const named = (checks.no_prices ?? []).join(', ')
    const more = missing - (checks.no_prices ?? []).length
    notes.push(
      `Your broker gave no prices for ${missing === 1 ? 'one stock' : `${figure.format(missing)} stocks`}, so ${missing === 1 ? 'it was' : 'they were'} left out: ${named}${more > 0 ? ` and ${figure.format(more)} more` : ''}.`
    )
  }
  if ((checks.rescaled ?? 0) > 0) {
    notes.push(
      `${figure.format(checks.rescaled ?? 0)} stock days came from before a split or bonus, so their prices were brought to the ones traded that day.`
    )
  }
  if (checks.unchecked > 0) {
    notes.push(
      `${figure.format(checks.unchecked)} stock days could not be compared, because NSE's file for the day was not there. They were still traded.`
    )
  }
  if (checks.volume_off > 0) {
    notes.push(
      `${figure.format(checks.volume_off)} stock days have a volume more than 10% away from NSE's. No rule in your strategies uses volume, so they were still traded.`
    )
  }
  if (checks.rough > 0) {
    notes.push(
      `On ${figure.format(checks.rough)} days an open trade had no 5-minute prices that match the daily ones, so the day's high and low were taken to go against it first.`
    )
  }
  return notes
}

/** How far the prices behind a result can be trusted. Tests from before the check show nothing. */
export function PriceChecks({ result, kind }: { result: TestResult; kind?: SetupKind }) {
  const thing = kind === 'option' ? 'option' : 'stock'
  const { checks, cautions = [] } = result
  if (!checks) return null
  const notes = notesOf(checks, cautions)
  const agreed = checks.checked - checks.left_out_count
  return (
    <Section
      title="Were the prices right?"
      detail={
        checks.checked > 0
          ? `Each ${thing}'s prices for each day were compared with NSE's own file. ${figure.format(agreed)} of ${figure.format(checks.checked)} ${thing} days agreed${agreed < checks.checked ? '; the others were left out' : ''}.`
          : "None of the prices could be compared with NSE's own file, so trust this result less."
      }
    >
      {notes.length > 0 ? (
        <ul
          className={cn(
            'text-text-2 flex list-inside list-disc flex-col gap-1 py-3 pl-8 text-sm',
            INSET
          )}
        >
          {notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      ) : null}
      {checks.left_out.length > 0 ? (
        <Table className={BOOK_TABLE} aria-label="Days left out">
          <TableHeader>
            <TableRow>
              <TableHead>Symbol</TableHead>
              <TableHead>Day</TableHead>
              <TableHead>What differed</TableHead>
              <TableHead className="text-right">Your broker</TableHead>
              <TableHead className="text-right">NSE</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {checks.left_out.map((row) => (
              <TableRow key={`${row.symbol}-${row.date}`}>
                <TableCell className="font-medium">{row.symbol}</TableCell>
                <TableCell>{shortDate.format(new Date(row.date))}</TableCell>
                <TableCell>{DIFFERS[row.what] ?? row.what}</TableCell>
                <TableCell className="text-right font-mono">
                  {row.broker === null ? MISSING : figure.format(row.broker)}
                </TableCell>
                <TableCell className="text-right font-mono">
                  {row.nse === null ? MISSING : figure.format(row.nse)}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      ) : null}
    </Section>
  )
}
