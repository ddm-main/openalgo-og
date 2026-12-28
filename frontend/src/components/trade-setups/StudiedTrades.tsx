import type { LessonGroup, SavedSetup, StudiedTrade } from '@/api/trade-setups'
import { BOOK_TABLE, signTone } from '@/components/books-a/bookStyles'
import { Money } from '@/components/stock-trading/FigureBand'
import { ChartSheet } from '@/components/trade-desk/ChartSheet'
import { dayTimeText, priceText } from '@/components/trade-desk/format'
import { EXITS } from '@/components/trade-desk/words'
import { Badge } from '@/components/ui/badge'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { cn } from '@/lib/utils'
import { LESSONS } from './lessonWords'

/** What the trades show, the costliest lesson first. */
export function LessonTable({ lessons }: { lessons: LessonGroup[] }) {
  return (
    <Table className={BOOK_TABLE} aria-label="What the trades show">
      <TableHeader>
        <TableRow>
          <TableHead>What happened</TableHead>
          <TableHead className="text-right">Trades</TableHead>
          <TableHead className="text-right">Profit after charges</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {lessons.map((row) => (
          <TableRow key={row.lesson}>
            <TableCell className="font-medium whitespace-normal">
              {LESSONS[row.lesson]?.title ?? row.lesson}
              <span className="text-text-2 block text-xs font-normal">
                {LESSONS[row.lesson]?.meaning}
              </span>
            </TableCell>
            <TableCell className="text-right font-mono">{row.trades}</TableCell>
            <TableCell className="text-right font-mono">
              <Money value={row.net} />
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

/** Each trade: why it was taken, how it ended, how far it went, and what it shows. */
export function StudiedTrades({ trades, setup }: { trades: StudiedTrade[]; setup: SavedSetup }) {
  const at = (seconds: number) => dayTimeText(new Date(seconds * 1000).toISOString())
  return (
    <Table className={cn(BOOK_TABLE, '[&_tbody_td]:py-1.5')} aria-label="Each trade">
      <TableHeader>
        <TableRow>
          <TableHead>Trade</TableHead>
          <TableHead>Entry</TableHead>
          <TableHead>Exit</TableHead>
          <TableHead className="text-right">Best and worst</TableHead>
          <TableHead className="text-right">Profit (₹)</TableHead>
          <TableHead>What it shows</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {trades.map((trade) => {
          const last = trade.exits[trade.exits.length - 1]
          return (
            <TableRow key={`${trade.symbol}-${trade.entry_time}`}>
              <TableCell className="font-medium">
                <ChartSheet
                  symbol={trade.symbol}
                  signalSymbol={trade.index ?? trade.symbol}
                  setupId={setup.id}
                  setupName={setup.name}
                  at={new Date(trade.entry_time * 1000)}
                />
                <span className="block text-xs font-normal">
                  <Badge
                    variant="outline"
                    className={trade.side === 'buy' ? 'text-buy' : 'text-sell'}
                  >
                    {trade.side === 'buy' ? 'Buy' : 'Sell'}
                  </Badge>{' '}
                  <span className="text-text-2 font-mono">{trade.quantity}</span>
                </span>
              </TableCell>
              <TableCell className="whitespace-nowrap">
                <span className="font-mono">{priceText(trade.entry_price)}</span>
                <span className="text-text-2 block text-xs">{at(trade.entry_time)}</span>
              </TableCell>
              <TableCell>
                <span className="font-mono">{priceText(last.price)}</span>
                <span className="text-text-2 block text-xs">
                  {EXITS[last.reason] ?? last.reason}, {at(last.time)}
                </span>
              </TableCell>
              <TableCell className="text-right font-mono">
                {trade.best_pct.toFixed(2)}%
                <span className="text-text-2 block text-xs">{trade.worst_pct.toFixed(2)}%</span>
              </TableCell>
              <TableCell className={cn('text-right font-mono', signTone(trade.net))}>
                {priceText(trade.net)}
              </TableCell>
              <TableCell className="min-w-64 whitespace-normal">
                {LESSONS[trade.lesson]?.title ?? trade.lesson}
                {trade.why ? (
                  <span className="text-text-2 block text-xs">Opened because {trade.why}</span>
                ) : null}
              </TableCell>
            </TableRow>
          )
        })}
      </TableBody>
    </Table>
  )
}
