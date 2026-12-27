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
import { StockDetailsButton } from './StockDetails'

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
  of: (stock: T) => ReactNode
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
}: {
  stocks: T[]
  label: string
  isMuted?: (stock: T) => boolean
  columns?: StockColumn<T>[]
}) {
  const trends = stocks.some((stock) => typeof stock.trend_pct === 'number')
  return (
    <Table className={BOOK_TABLE} aria-label={label}>
      <TableHeader>
        <TableRow>
          <TableHead>Stock</TableHead>
          <TableHead>For</TableHead>
          <TableHead className="text-right">Price</TableHead>
          {trends ? <TableHead className="text-right">Trend</TableHead> : null}
          <TableHead className="text-right">Day change</TableHead>
          <TableHead className="text-right">Volume</TableHead>
          <TableHead className="text-right">Market cap (Cr)</TableHead>
          {columns.map((column) => (
            <TableHead key={column.title} className={cn(column.right && 'text-right')}>
              <span className={cn(column.hidden && 'sr-only')}>{column.title}</span>
            </TableHead>
          ))}
        </TableRow>
      </TableHeader>
      <TableBody>
        {stocks.map((stock) => (
          <TableRow key={stock.symbol} className={cn(isMuted?.(stock) && 'opacity-50')}>
            <TableCell>
              <StockDetailsButton symbol={stock.symbol} />
              <span className="text-text-3 block max-w-56 truncate text-xs">{stock.name}</span>
            </TableCell>
            <TableCell>
              <Badge variant="outline" className={stock.side === 'buy' ? 'text-buy' : 'text-sell'}>
                {stock.side === 'buy' ? 'Buy' : 'Sell'}
              </Badge>
            </TableCell>
            <TableCell className="text-right font-mono">{paise.format(stock.price)}</TableCell>
            {trends ? (
              <TableCell className={cn('text-right font-mono', signTone(stock.trend_pct ?? 0))}>
                {typeof stock.trend_pct === 'number' ? signed(stock.trend_pct) : MISSING}
              </TableCell>
            ) : null}
            <TableCell className={cn('text-right font-mono', signTone(stock.change_pct))}>
              {signed(stock.change_pct)}
            </TableCell>
            <TableCell className="text-right">
              <Volume stock={stock} />
            </TableCell>
            <TableCell className="text-right font-mono">
              {stock.market_cap === null ? MISSING : whole.format(stock.market_cap / CRORE)}
            </TableCell>
            {columns.map((column) => (
              <TableCell key={column.title} className={cn(column.right && 'text-right')}>
                {column.of(stock)}
              </TableCell>
            ))}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}
