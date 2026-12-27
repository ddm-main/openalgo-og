import type { ReactNode } from 'react'
import type { SetupResult, TestResult, TestTrade, Totals } from '@/api/trade-setups'
import { BOOK_TABLE, signTone } from '@/components/books-a/bookStyles'
import { Section } from '@/components/stock-trading/Section'
import { EXITS, MISSED } from '@/components/trade-desk/words'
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

/** 13 as 1 pm. */
const clockHour = (hour: number): string =>
  `${hour > 12 ? hour - 12 : hour} ${hour < 12 ? 'am' : 'pm'}`

/** Fewer trades than this say little about a strategy. */
export const FEW_TRADES = 30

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
}

function BriefTable({ label, first, rows }: { label: string; first: string; rows: BriefRow[] }) {
  return (
    <Table className={BOOK_TABLE} aria-label={label}>
      <TableHeader>
        <TableRow>
          <TableHead>{first}</TableHead>
          <TableHead className="text-right">Trades</TableHead>
          <TableHead className="text-right">Won</TableHead>
          <TableHead className="text-right">Profit after charges (₹)</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((row) => (
          <TableRow key={row.id}>
            <TableCell>{row.name}</TableCell>
            <TableCell className="text-right font-mono">{row.trades}</TableCell>
            <TableCell className="text-right font-mono">{row.wins}</TableCell>
            <TableCell className="text-right font-mono">{money(row.net)}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

/** Each exit on a line of its own: the price, then when and why. */
function Exits({ trade }: { trade: TestTrade }) {
  return trade.exits.map((exit) => {
    const when = new Date(exit.time * 1000)
    // A swing trade closes on a later day than it opened.
    const sameDay = shortDate.format(when) === shortDate.format(new Date(trade.entry_time * 1000))
    const on = sameDay ? '' : `${shortDate.format(when)}, `
    return (
      <span key={`${exit.time}-${exit.reason}`} className="block">
        <span className="font-mono">{paise.format(exit.price)}</span>
        <span className="text-text-2 block text-xs">
          {EXITS[exit.reason] ?? exit.reason}
          {trade.exits.length > 1 ? `, ${exit.quantity}` : ''}, {on}
          {clock.format(when)}
        </span>
      </span>
    )
  })
}

/** The buys after the first one, which make the entry price an average. */
function moreOf(trade: TestTrade): string {
  const each = (trade.more ?? []).map((buy) => `${buy.quantity} at ${paise.format(buy.price)}`)
  const verb = trade.side === 'buy' ? 'Bought' : 'Sold'
  return `${verb} more: ${each.join(', ')}. The first was at ${paise.format(trade.first_price ?? trade.entry_price)}`
}

/** Every trade of a past test, or of one of its days. */
export function TradeTable({
  trades,
  label = 'Every trade',
}: {
  trades: TestTrade[]
  label?: string
}) {
  return (
    <Table className={cn(BOOK_TABLE, '[&_tbody_td]:py-1.5')} aria-label={label}>
      <TableHeader>
        <TableRow>
          <TableHead>Symbol</TableHead>
          <TableHead>Side</TableHead>
          <TableHead>Entry</TableHead>
          <TableHead>Exit</TableHead>
          <TableHead className="text-right">Profit (₹)</TableHead>
          <TableHead className="text-right">Charges (₹)</TableHead>
          <TableHead className="text-right">Stop loss</TableHead>
          <TableHead className="text-right">Target</TableHead>
          <TableHead>Why</TableHead>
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
                <span className="text-text-2 block font-mono text-xs">{trade.quantity}</span>
              </TableCell>
              <TableCell className="whitespace-nowrap">
                <span className="font-mono">{paise.format(trade.entry_price)}</span>
                <span className="text-text-2 block text-xs">
                  {shortDate.format(entered)}, {clock.format(entered)}
                </span>
              </TableCell>
              <TableCell>
                <Exits trade={trade} />
              </TableCell>
              <TableCell className={cn('text-right font-mono', signTone(trade.net))}>
                {paise.format(trade.net)}
              </TableCell>
              <TableCell className="text-right font-mono">{paise.format(trade.charges)}</TableCell>
              <TableCell className="text-right font-mono">
                {paise.format(trade.stop)}
                {judged}
              </TableCell>
              <TableCell className="text-right font-mono">
                {trade.target === null ? MISSING : paise.format(trade.target)}
                {trade.target === null ? null : judged}
              </TableCell>
              <TableCell className="text-text-2 min-w-64 text-xs whitespace-normal">
                {trade.why ? <span className="block">Opened because {trade.why}</span> : null}
                {trade.kept ? <span className="block">Kept for swing</span> : null}
                {trade.more?.length ? <span className="block">{moreOf(trade)}</span> : null}
              </TableCell>
            </TableRow>
          )
        })}
      </TableBody>
    </Table>
  )
}

/** Where one strategy's result came from. */
export function Breakdown({ result }: { result: SetupResult }) {
  const { earlier, latest, latest_from, hours } = result
  return (
    <>
      {earlier && latest && latest_from ? (
        <Section
          title="Earlier days and the latest days"
          detail={`The latest days, from ${shortDate.format(new Date(latest_from))}, are kept apart. Trust a change made to suit the earlier days only when the latest days agree.`}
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
          {hours.length > 1 ? (
            <Section title="By time of entry">
              <BriefTable
                label="By time of entry"
                first="Trades opened"
                rows={hours.map((row) => ({
                  ...row,
                  id: String(row.hour),
                  name: `${clockHour(row.hour)} to ${clockHour(row.hour + 1)}`,
                }))}
              />
            </Section>
          ) : null}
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
    </>
  )
}

/** Each tested strategy, then all of them trading at once when there are several. */
export function resultsOf(result: TestResult): SetupResult[] {
  return result.together
    ? [...result.setups, { ...result.together, name: 'All together' }]
    : result.setups
}

/** Every tested strategy beside the others. */
export function SetupComparison({ results }: { results: SetupResult[] }) {
  return (
    <Figures
      label="Strategies compared"
      columns={results.map((setup) => ({ name: setup.name, totals: setup.all }))}
    />
  )
}
