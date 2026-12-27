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
  by_time: 'usual by this time',
  full_day: '30-day average',
  off: '',
}

/** Listed stocks with the values they were listed on. `action` adds a last column. */
export function StockTable<T extends ListedStock>({
  stocks,
  label,
  isMuted,
  added,
  action,
}: {
  stocks: T[]
  label: string
  isMuted?: (stock: T) => boolean
  added?: (stock: T) => string
  action?: (stock: T) => ReactNode
}) {
  return (
    <Table className={BOOK_TABLE} aria-label={label}>
      <TableHeader>
        <TableRow>
          <TableHead>Stock</TableHead>
          <TableHead>For</TableHead>
          <TableHead className="text-right">Price</TableHead>
          <TableHead className="text-right">Day change</TableHead>
          <TableHead className="text-right">Volume</TableHead>
          <TableHead className="text-right">Compared with</TableHead>
          <TableHead className="text-right">Market cap (crore)</TableHead>
          {added ? <TableHead>Added</TableHead> : null}
          {action ? (
            <TableHead>
              <span className="sr-only">Actions</span>
            </TableHead>
          ) : null}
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
            <TableCell className={cn('text-right font-mono', signTone(stock.change_pct))}>
              {stock.change_pct > 0 ? '+' : ''}
              {stock.change_pct.toFixed(2)}%
            </TableCell>
            <TableCell className="text-right font-mono">{whole.format(stock.volume)}</TableCell>
            <TableCell className="text-right">
              {stock.compared_volume === null ? (
                MISSING
              ) : (
                <>
                  <span className="font-mono">{whole.format(stock.compared_volume)}</span>
                  <span className="text-text-3 block text-xs">
                    {VOLUME_RULES[stock.volume_rule]}
                  </span>
                </>
              )}
            </TableCell>
            <TableCell className="text-right font-mono">
              {stock.market_cap === null ? MISSING : whole.format(stock.market_cap / CRORE)}
            </TableCell>
            {added ? <TableCell className="font-mono">{added(stock)}</TableCell> : null}
            {action ? <TableCell className="text-right">{action(stock)}</TableCell> : null}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}
