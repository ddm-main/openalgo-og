import { ArrowDown, ArrowUp } from 'lucide-react'
import type { ReactNode } from 'react'
import type { ListedStock } from '@/api/stock-trading'
import { BOOK_TABLE, signTone } from '@/components/books-a/bookStyles'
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
import { HOLD_WORDS } from './holds'
import { type ChartDay, StockDetailsButton } from './StockDetails'
import { type StockSort, startOf } from './stockSort'

const CRORE = 10_000_000
const whole = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 })
const paise = new Intl.NumberFormat('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

const VOLUME_RULES: Record<ListedStock['volume_rule'], string> = {
  by_time: 'usual by then',
  full_day: '30-day average',
  off: '',
}

const signed = (value: number) => `${value > 0 ? '+' : ''}${value.toFixed(2)}%`

function Volume({ stock }: { stock: ListedStock }) {
  if (!stock.compared_volume) return <span className="font-mono">{whole.format(stock.volume)}</span>
  return (
    <span title={`${whole.format(stock.volume)} shares`}>
      <span className="font-mono">{(stock.volume / stock.compared_volume).toFixed(1)}x</span>
      <span className="text-text-3 block text-xs">{VOLUME_RULES[stock.volume_rule]}</span>
    </span>
  )
}

/** An extra column of a list of stocks. */
export interface StockColumn<T> {
  title: string
  /** Read out in place of a title that is not drawn. */
  hidden?: boolean
  right?: boolean
  /** Drawn right after the stock, not after its values. */
  early?: boolean
  /** The order its heading sorts by. */
  sort?: StockSort['key']
  of: (stock: T) => ReactNode
}

/** A list's order, and how its headings change it. */
export interface Sorting {
  sort: StockSort | null
  onSort: (sort: StockSort) => void
}

/** A column's heading. With an order to change, a click sorts by it and a second turns it round. */
function Heading({
  title,
  by,
  right,
  sorting,
}: {
  title: string
  by?: StockSort['key']
  right?: boolean
  sorting?: Sorting
}) {
  if (!by || !sorting) return <TableHead className={cn(right && 'text-right')}>{title}</TableHead>
  const { sort, onSort } = sorting
  const now = sort?.key === by ? sort : null
  const Arrow = now?.down ? ArrowDown : ArrowUp
  return (
    <TableHead
      className={cn(right && 'text-right')}
      aria-sort={now ? (now.down ? 'descending' : 'ascending') : 'none'}
    >
      <button
        type="button"
        className="hover:text-foreground inline-flex min-h-6 cursor-pointer items-center gap-1"
        onClick={() => onSort(now ? { ...now, down: !now.down } : startOf(by))}
      >
        {title}
        {now ? <Arrow aria-hidden className="size-3" /> : null}
      </button>
    </TableHead>
  )
}

/** How far a price went by the close: good for a buy when up, for a sell when down. */
export function ByTheClose({ stock, close }: { stock: ListedStock; close: number | null }) {
  if (close === null) return MISSING
  const moved = (close / stock.price - 1) * 100
  return (
    <span className={cn('font-mono', signTone(stock.side === 'buy' ? moved : -moved))}>
      {signed(moved)}
    </span>
  )
}

/** Listed stocks with the values they were listed on, then any columns of the page's own. */
export function StockTable<T extends ListedStock>({
  stocks,
  label,
  isMuted,
  columns = [],
  sorting,
  chart,
}: {
  stocks: T[]
  label: string
  isMuted?: (stock: T) => boolean
  columns?: StockColumn<T>[]
  sorting?: Sorting
  /** Given when a stock opens with its chart. */
  chart?: ChartDay
}) {
  const trends = stocks.some((stock) => typeof stock.trend_pct === 'number')
  const weeks = stocks.some((stock) => stock.week_pct !== undefined)
  const first = columns.filter((column) => column.early)
  const last = columns.filter((column) => !column.early)
  const headOf = (column: StockColumn<T>) =>
    column.hidden ? (
      <TableHead key={column.title}>
        <span className="sr-only">{column.title}</span>
      </TableHead>
    ) : (
      <Heading
        key={column.title}
        title={column.title}
        by={column.sort}
        right={column.right}
        sorting={sorting}
      />
    )
  const cellOf = (column: StockColumn<T>, stock: T) => (
    <TableCell key={column.title} className={cn(column.right && 'text-right')}>
      {column.of(stock)}
    </TableCell>
  )
  return (
    <Table className={BOOK_TABLE} aria-label={label}>
      <TableHeader>
        <TableRow>
          <Heading title="Stock" by="name" sorting={sorting} />
          <Heading title="For" by="side" sorting={sorting} />
          {first.map(headOf)}
          <Heading title="Price" by="price" right sorting={sorting} />
          {trends ? <Heading title="Trend" by="trend" right sorting={sorting} /> : null}
          <Heading title="Day change" by="change" right sorting={sorting} />
          {weeks ? <Heading title="7 days" by="week" right sorting={sorting} /> : null}
          <Heading title="Volume" by="volume" right sorting={sorting} />
          <Heading title="Market cap (Cr)" by="market_cap" right sorting={sorting} />
          {last.map(headOf)}
        </TableRow>
      </TableHeader>
      <TableBody>
        {stocks.map((stock) => (
          <TableRow key={stock.symbol} className={cn(isMuted?.(stock) && 'opacity-50')}>
            <TableCell>
              <StockDetailsButton stock={stock} chart={chart} />
              <span className="text-text-3 block max-w-56 truncate text-xs">{stock.name}</span>
            </TableCell>
            <TableCell>
              <Badge variant="outline" className={stock.side === 'buy' ? 'text-buy' : 'text-sell'}>
                {stock.side === 'buy' ? 'Buy' : 'Sell'}
              </Badge>
              <span className="text-text-2 block text-xs">{HOLD_WORDS[stock.hold]}</span>
            </TableCell>
            {first.map((column) => cellOf(column, stock))}
            <TableCell className="text-right font-mono">{paise.format(stock.price)}</TableCell>
            {trends ? (
              <TableCell className={cn('text-right font-mono', signTone(stock.trend_pct ?? 0))}>
                {typeof stock.trend_pct === 'number' ? signed(stock.trend_pct) : MISSING}
              </TableCell>
            ) : null}
            <TableCell className={cn('text-right font-mono', signTone(stock.change_pct))}>
              {signed(stock.change_pct)}
            </TableCell>
            {weeks ? (
              <TableCell className={cn('text-right font-mono', signTone(stock.week_pct ?? 0))}>
                {typeof stock.week_pct === 'number' ? signed(stock.week_pct) : MISSING}
              </TableCell>
            ) : null}
            <TableCell className="text-right">
              <Volume stock={stock} />
            </TableCell>
            <TableCell className="text-right font-mono">
              {stock.market_cap === null ? MISSING : whole.format(stock.market_cap / CRORE)}
            </TableCell>
            {last.map((column) => cellOf(column, stock))}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}
