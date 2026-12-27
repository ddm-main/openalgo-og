import type { ReactNode } from 'react'
import type { SetupResult, TestResult, TestTrade, Totals } from '@/api/trade-setups'
import { BOOK_TABLE, signTone } from '@/components/books-a/bookStyles'
import { Section } from '@/components/stock-trading/Section'
import { DAY_ENDS, EXITS, MISSED } from '@/components/trade-desk/words'
import { Badge } from '@/components/ui/badge'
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

const rupees = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 })
const paise = new Intl.NumberFormat('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const shortDate = new Intl.DateTimeFormat('en-IN', {
  day: 'numeric',
  month: 'short',
  timeZone: 'Asia/Kolkata',
})
const clock = new Intl.DateTimeFormat('en-IN', {
  hour: 'numeric',
  minute: '2-digit',
  timeZone: 'Asia/Kolkata',
})

/** Fewer trades than this say little about a setup. */
const FEW_TRADES = 30

const money = (value: number | null): ReactNode =>
  value === null ? MISSING : <span className={signTone(value)}>{rupees.format(value)}</span>

const FIGURES: { label: string; of: (totals: Totals) => ReactNode }[] = [
  { label: 'Profit after charges (₹)', of: (t) => money(t.net) },
  { label: 'Charges (₹)', of: (t) => rupees.format(t.charges) },
  { label: 'Trades', of: (t) => t.trades },
  { label: 'Trades won', of: (t) => (t.win_rate === null ? MISSING : `${t.win_rate}%`) },
  { label: 'Average win (₹)', of: (t) => money(t.average_win) },
  { label: 'Average loss (₹)', of: (t) => money(t.average_loss) },
  { label: 'Won for each rupee lost', of: (t) => t.profit_factor ?? MISSING },
  { label: 'Largest fall from a high (₹)', of: (t) => rupees.format(t.largest_fall) },
  { label: 'Most losing trades in a row', of: (t) => t.losing_row },
]

function Figures({
  label,
  columns,
}: {
  label: string
  columns: { name: string; totals: Totals }[]
}) {
  return (
    <Table className={BOOK_TABLE} aria-label={label}>
      <TableHeader>
        <TableRow>
          <TableHead>
            <span className="sr-only">Figure</span>
          </TableHead>
          {columns.map((column) => (
            <TableHead key={column.name} className="text-right">
              {column.name}
            </TableHead>
          ))}
        </TableRow>
      </TableHeader>
      <TableBody>
        {FIGURES.map((figure) => (
          <TableRow key={figure.label}>
            <TableCell>{figure.label}</TableCell>
            {columns.map((column) => (
              <TableCell key={column.name} className="text-right font-mono">
                {figure.of(column.totals)}
              </TableCell>
            ))}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

interface BriefRow {
  id: string
  name: string
  trades: number
  wins: number
  net: number
  note?: string
}

function BriefTable({ label, first, rows }: { label: string; first: string; rows: BriefRow[] }) {
  const noted = rows.some((row) => row.note)
  return (
    <Table className={BOOK_TABLE} aria-label={label}>
      <TableHeader>
        <TableRow>
          <TableHead>{first}</TableHead>
          <TableHead className="text-right">Trades</TableHead>
          <TableHead className="text-right">Won</TableHead>
          <TableHead className="text-right">Profit after charges (₹)</TableHead>
          {noted ? <TableHead>Day ended by</TableHead> : null}
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((row) => (
          <TableRow key={row.id}>
            <TableCell>{row.name}</TableCell>
            <TableCell className="text-right font-mono">{row.trades}</TableCell>
            <TableCell className="text-right font-mono">{row.wins}</TableCell>
            <TableCell className="text-right font-mono">{money(row.net)}</TableCell>
            {noted ? <TableCell>{row.note}</TableCell> : null}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

function exitsOf(trade: TestTrade): string {
  return trade.exits
    .map((exit) => {
      const reason = EXITS[exit.reason] ?? exit.reason
      const when = new Date(exit.time * 1000)
      // A swing trade closes on a later day than it opened.
      const sameDay = shortDate.format(when) === shortDate.format(new Date(trade.entry_time * 1000))
      const on = sameDay ? '' : ` on ${shortDate.format(when)}`
      return `${reason}, ${exit.quantity} at ${paise.format(exit.price)}${on}`
    })
    .join('; ')
}

/** The buys after the first one, which make the entry price an average. */
function moreOf(trade: TestTrade): string {
  const each = (trade.more ?? []).map((buy) => `${buy.quantity} at ${paise.format(buy.price)}`)
  const verb = trade.side === 'buy' ? 'Bought' : 'Sold'
  return `${verb} more: ${each.join(', ')}. The first was at ${paise.format(trade.first_price ?? trade.entry_price)}`
}

function TradeTable({ trades }: { trades: TestTrade[] }) {
  return (
    <Table className={BOOK_TABLE} aria-label="Every trade">
      <TableHeader>
        <TableRow>
          <TableHead>Symbol</TableHead>
          <TableHead>Side</TableHead>
          <TableHead>Entered</TableHead>
          <TableHead className="text-right">Quantity</TableHead>
          <TableHead className="text-right">Entry price</TableHead>
          <TableHead className="text-right">Stop loss</TableHead>
          <TableHead className="text-right">Target</TableHead>
          <TableHead>Exit</TableHead>
          <TableHead className="text-right">Charges (₹)</TableHead>
          <TableHead className="text-right">Profit after charges (₹)</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {trades.map((trade) => {
          const entered = new Date(trade.entry_time * 1000)
          // An option can be judged on its index, whose prices look nothing like its own.
          const judged =
            trade.judged_on && trade.judged_on !== trade.symbol ? (
              <span className="text-text-2 block font-sans text-xs">{trade.judged_on}</span>
            ) : null
          return (
            <TableRow key={`${trade.setup ?? ''}-${trade.symbol}-${trade.entry_time}`}>
              <TableCell className="font-medium">
                {trade.symbol}
                {trade.setup ? (
                  <span className="text-text-2 block text-xs font-normal">{trade.setup}</span>
                ) : null}
              </TableCell>
              <TableCell>
                <Badge
                  variant="outline"
                  className={trade.side === 'buy' ? 'text-buy' : 'text-sell'}
                >
                  {trade.side === 'buy' ? 'Buy' : 'Sell'}
                </Badge>
              </TableCell>
              <TableCell className="whitespace-nowrap">
                {shortDate.format(entered)}, {clock.format(entered)}
              </TableCell>
              <TableCell className="text-right font-mono">{trade.quantity}</TableCell>
              <TableCell className="text-right font-mono">
                {paise.format(trade.entry_price)}
              </TableCell>
              <TableCell className="text-right font-mono">
                {paise.format(trade.stop)}
                {judged}
              </TableCell>
              <TableCell className="text-right font-mono">
                {trade.target === null ? MISSING : paise.format(trade.target)}
                {trade.target === null ? null : judged}
              </TableCell>
              <TableCell className="min-w-64 whitespace-normal">
                {exitsOf(trade)}
                {trade.kept ? (
                  <span className="text-text-2 block text-xs">Kept for swing</span>
                ) : null}
                {trade.more?.length ? (
                  <span className="text-text-2 block text-xs">{moreOf(trade)}</span>
                ) : null}
                {trade.why ? (
                  <span className="text-text-2 block text-xs">Opened because {trade.why}</span>
                ) : null}
              </TableCell>
              <TableCell className="text-right font-mono">{paise.format(trade.charges)}</TableCell>
              <TableCell className={cn('text-right font-mono', signTone(trade.net))}>
                {paise.format(trade.net)}
              </TableCell>
            </TableRow>
          )
        })}
      </TableBody>
    </Table>
  )
}

/** One setup's figures in detail. */
export function SetupDetail({ result }: { result: SetupResult }) {
  const { earlier, latest, latest_from } = result
  const few = result.all.trades < FEW_TRADES
  return (
    <>
      {earlier && latest && latest_from ? (
        <Section
          title="Earlier days and the latest days"
          detail={`The latest days, from ${shortDate.format(new Date(latest_from))}, are kept apart. If you change the setup to suit the earlier days, trust it only when the latest days agree.`}
        >
          <Figures
            label="Earlier days and the latest days"
            columns={[
              { name: 'Earlier days', totals: earlier },
              { name: 'Latest days', totals: latest },
            ]}
          />
        </Section>
      ) : null}
      {result.all.trades > 0 ? (
        <>
          <Section title="By how trades closed">
            <BriefTable
              label="By how trades closed"
              first="Last exit"
              rows={result.exits.map((row) => ({
                ...row,
                id: row.reason,
                name: EXITS[row.reason] ?? row.reason,
              }))}
            />
          </Section>
          <Section title="Buying and selling">
            <BriefTable
              label="Buying and selling"
              first="Side"
              rows={result.sides.map((row) => ({
                ...row,
                id: row.side,
                name: row.side === 'buy' ? 'Buy' : 'Sell',
              }))}
            />
          </Section>
          <Section title="By symbol">
            <BriefTable
              label="By symbol"
              first="Symbol"
              rows={result.stocks.map((row) => ({ ...row, id: row.symbol, name: row.symbol }))}
            />
          </Section>
        </>
      ) : null}
      <Section title="By day">
        <BriefTable
          label="By day"
          first="Day"
          rows={result.days.map((row) => ({
            ...row,
            id: row.date,
            name: shortDate.format(new Date(row.date)),
            note: row.ended ? (DAY_ENDS[row.ended] ?? row.ended) : undefined,
          }))}
        />
      </Section>
      {result.missed.length > 0 ? (
        <Section title="Signals not traded" detail="What your limits and checks kept you out of.">
          <Table className={BOOK_TABLE} aria-label="Signals not traded">
            <TableHeader>
              <TableRow>
                <TableHead>Reason</TableHead>
                <TableHead className="text-right">Signals</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {result.missed.map((row) => (
                <TableRow key={row.reason}>
                  <TableCell>{MISSED[row.reason] ?? row.reason}</TableCell>
                  <TableCell className="text-right font-mono">{row.count}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Section>
      ) : null}
      {result.trades.length > 0 ? (
        <Section
          title="Every trade"
          detail={
            few
              ? `Only ${result.all.trades} ${result.all.trades === 1 ? 'trade' : 'trades'}. Fewer than ${FEW_TRADES} say little about how a setup will do.`
              : undefined
          }
        >
          <TradeTable trades={result.trades} />
        </Section>
      ) : null}
    </>
  )
}

/** Each tested setup, then all of them trading at once when there are several. */
export function resultsOf(result: TestResult): SetupResult[] {
  return result.together
    ? [...result.setups, { ...result.together, name: 'All together' }]
    : result.setups
}

/** Every tested setup beside the others. */
export function SetupComparison({ results }: { results: SetupResult[] }) {
  return (
    <Figures
      label="Setups compared"
      columns={results.map((setup) => ({ name: setup.name, totals: setup.all }))}
    />
  )
}
