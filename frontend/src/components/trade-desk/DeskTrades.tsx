import { type ReactNode, useState } from 'react'
import { type DeskTrade, tradeDeskApi } from '@/api/trade-desk'
import { BOOK_TABLE, signTone } from '@/components/books-a/bookStyles'
import { Section } from '@/components/stock-trading/Section'
import { FIELD } from '@/components/trade-setups/SettingField'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { MICRO, MISSING } from '@/lib/classes'
import { cn } from '@/lib/utils'
import { ChartSheet } from './ChartSheet'
import { dayTimeText, priceText, typedNumber } from './format'
import { ModeBadge } from './ModeBadge'
import { useDeskAction } from './useDeskAction'
import { EXITS } from './words'

/** A trade's symbol, which opens the chart its strategy traded on. */
function ChartButton({ trade }: { trade: DeskTrade }) {
  const { symbol, signal_symbol, setup, setup_id, opened_at, closed_at } = trade
  return (
    <ChartSheet
      symbol={symbol}
      signalSymbol={signal_symbol}
      setupId={setup_id}
      setupName={setup}
      // An open trade is watched on today's chart, whenever it was opened.
      at={opened_at && closed_at ? new Date(opened_at) : null}
    />
  )
}

const price = (value: number | null): ReactNode => (value === null ? MISSING : priceText(value))

function Side({ trade }: { trade: DeskTrade }) {
  return (
    <Badge variant="outline" className={trade.action === 'BUY' ? 'text-buy' : 'text-sell'}>
      {trade.action === 'BUY' ? 'Buy' : 'Sell'}
    </Badge>
  )
}

/** Move one trade's stop loss or target. An untouched field keeps its price. */
function EditLevels({ trade }: { trade: DeskTrade }) {
  const [open, setOpen] = useState(false)
  const [stop, setStop] = useState('')
  const [target, setTarget] = useState('')
  const save = useDeskAction(
    async () => {
      const next = { stop: typedNumber(stop), target: typedNumber(target) }
      if (Number.isNaN(next.stop) || Number.isNaN(next.target)) {
        throw new Error('Enter prices above zero.')
      }
      await tradeDeskApi.levels(trade.id, next.stop, next.target)
    },
    {
      said: 'Change sent. It shows here in a few seconds.',
      fallback: 'The change could not be saved. Try again.',
      onDone: () => setOpen(false),
    }
  )
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (next) {
          setStop('')
          setTarget('')
        }
        setOpen(next)
      }}
    >
      <DialogTrigger asChild>
        <Button variant="outline" size="sm" aria-label={`Change ${trade.symbol}`}>
          Change
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Change {trade.symbol}</DialogTitle>
          <DialogDescription>
            Prices of {trade.judged_on}. Leave a field empty to keep it as it is.
          </DialogDescription>
        </DialogHeader>
        <div className="flex flex-wrap gap-4">
          {(
            [
              ['Stop loss', trade.stop, stop, setStop],
              ['Target', trade.target, target, setTarget],
            ] as const
          ).map(([label, now, value, set]) => (
            <label key={label} className="flex flex-col gap-1">
              <span className={MICRO}>{label}</span>
              <Input
                type="number"
                step="any"
                min={0}
                className={cn(FIELD, 'w-36 font-mono')}
                placeholder={now === null ? 'None' : now.toFixed(2)}
                value={value}
                onChange={(event) => set(event.target.value)}
              />
            </label>
          ))}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => setOpen(false)}>
            Cancel
          </Button>
          <Button
            disabled={save.isPending || (stop.trim() === '' && target.trim() === '')}
            onClick={() => save.mutate()}
          >
            Save
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function OpenActions({ trade }: { trade: DeskTrade }) {
  const close = useDeskAction(() => tradeDeskApi.close(trade.id), {
    said: `Closing ${trade.symbol}.`,
    fallback: 'The trade could not be closed here. Close it in your broker.',
  })
  const answer = useDeskAction((held: boolean) => tradeDeskApi.answer(trade.id, held), {
    fallback: 'Your answer could not be saved. Try again.',
  })
  if (trade.status === 'check') {
    return (
      <span className="flex items-center justify-end gap-2">
        <span className="text-sm">Do you still hold it?</span>
        <Button
          variant="outline"
          size="sm"
          disabled={answer.isPending}
          aria-label={`Yes, I hold ${trade.symbol}`}
          onClick={() => answer.mutate(true)}
        >
          Yes
        </Button>
        <Button
          variant="outline"
          size="sm"
          disabled={answer.isPending}
          aria-label={`No, I do not hold ${trade.symbol}`}
          onClick={() => answer.mutate(false)}
        >
          No
        </Button>
      </span>
    )
  }
  if (trade.status !== 'open' || trade.closing) return null
  return (
    <span className="flex justify-end gap-2">
      <EditLevels trade={trade} />
      <Button
        variant="outline"
        size="sm"
        disabled={close.isPending}
        aria-label={`Close ${trade.symbol}`}
        onClick={() => close.mutate()}
      >
        Close
      </Button>
    </span>
  )
}

/** Why the trade was opened, what it cost, and what its first stop loss would lose. */
function Why({ trade }: { trade: DeskTrade }) {
  if (trade.amount === null) return null
  const risked = trade.risked === null ? '' : `, ₹${priceText(trade.risked)} at risk`
  const bigger = trade.action === 'BUY' ? 'Bought more' : 'Sold more'
  const added =
    trade.added === 0 ? '' : `${bigger} ${trade.added === 1 ? 'once' : `${trade.added} times`}. `
  return (
    <span className="text-text-2 block text-xs">
      {trade.why ? `Opened because ${trade.why}. ` : null}
      {added}₹{priceText(trade.amount)} used{risked}
      {trade.score === null ? null : `. Score ${trade.score} of 100`}
      {trade.ai ? <span className="block">AI check: {trade.ai}</span> : null}
    </span>
  )
}

function stateOf(trade: DeskTrade): string {
  if (trade.note) return trade.note
  if (trade.status === 'check') return 'Needs you'
  if (trade.closing) return 'Closing'
  if (trade.status !== 'open') return 'Order sent'
  return trade.kept ? 'Kept for swing' : 'Open'
}

const clock = new Intl.DateTimeFormat('en-IN', { timeStyle: 'medium', timeZone: 'Asia/Kolkata' })

/** The open trades of one running strategy, under its name and what they make together. */
function StrategyTrades({ trades }: { trades: DeskTrade[] }) {
  const [{ setup, mode }] = trades
  const total = trades.reduce((sum, trade) => sum + trade.money, 0)
  return (
    <TableBody>
      <TableRow className="bg-raised">
        <th scope="rowgroup" colSpan={5} className="px-3 py-1.5 text-left text-sm font-medium">
          <span className="mr-2">{setup}</span>
          <ModeBadge mode={mode} />
        </th>
        <TableCell className={cn('text-right font-mono', signTone(total))}>
          {priceText(total)}
        </TableCell>
        <TableCell colSpan={2} />
      </TableRow>
      {trades.map((trade) => (
        <TableRow key={trade.id}>
          <TableCell>
            <ChartButton trade={trade} />
            <span className="mt-0.5 flex items-center gap-2">
              <Side trade={trade} />
              <span className="font-mono">{trade.held}</span>
            </span>
          </TableCell>
          <TableCell className="text-right font-mono">{price(trade.entry_price)}</TableCell>
          <TableCell className="text-right font-mono">{price(trade.last_price)}</TableCell>
          <TableCell className="text-right font-mono">{price(trade.stop)}</TableCell>
          <TableCell className="text-right font-mono">{price(trade.target)}</TableCell>
          <TableCell className={cn('text-right font-mono', signTone(trade.money))}>
            {priceText(trade.money)}
          </TableCell>
          <TableCell className="min-w-56 whitespace-normal">
            {stateOf(trade)}
            <Why trade={trade} />
            {trade.judged_on === trade.symbol ? null : (
              <span className="text-text-2 block text-xs">
                Stop loss and target are {trade.judged_on} levels
              </span>
            )}
          </TableCell>
          <TableCell className="text-right">
            <OpenActions trade={trade} />
          </TableCell>
        </TableRow>
      ))}
    </TableBody>
  )
}

/** Every open trade, under the strategy that took it. */
export function OpenTrades({
  trades,
  pricedAt,
}: {
  trades: DeskTrade[]
  /** When live prices were last read, or null before the first time. */
  pricedAt: string | null
}) {
  const byRun = new Map<number, DeskTrade[]>()
  for (const trade of trades) {
    const own = byRun.get(trade.run_id)
    if (own) own.push(trade)
    else byRun.set(trade.run_id, [trade])
  }
  return (
    <Section
      title="Open trades"
      detail={pricedAt ? `Prices at ${clock.format(new Date(pricedAt))}.` : undefined}
    >
      <Table className={BOOK_TABLE} aria-label="Open trades">
        <TableHeader>
          <TableRow>
            <TableHead>Symbol</TableHead>
            <TableHead className="text-right">Entry price</TableHead>
            <TableHead className="text-right">Price now</TableHead>
            <TableHead className="text-right">Stop loss</TableHead>
            <TableHead className="text-right">Target</TableHead>
            <TableHead className="text-right">After charges (₹)</TableHead>
            <TableHead>State</TableHead>
            <TableHead>
              <span className="sr-only">Change or close</span>
            </TableHead>
          </TableRow>
        </TableHeader>
        {[...byRun].map(([id, own]) => (
          <StrategyTrades key={id} trades={own} />
        ))}
      </Table>
    </Section>
  )
}

/** Trades of one day that have ended, and any of them still open. */
export function ClosedTrades({
  trades,
  title = 'Closed today',
  actions,
}: {
  trades: DeskTrade[]
  title?: string
  actions?: ReactNode
}) {
  return (
    <Section title={title} actions={actions}>
      <Table className={cn(BOOK_TABLE, '[&_tbody_td]:py-1.5')} aria-label={title}>
        <TableHeader>
          <TableRow>
            <TableHead>Symbol</TableHead>
            <TableHead>Side</TableHead>
            <TableHead>Entry</TableHead>
            <TableHead>Exit</TableHead>
            <TableHead className="text-right">Profit (₹)</TableHead>
            <TableHead>Why</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {trades.map((trade) => (
            <TableRow key={trade.id}>
              <TableCell>
                <ChartButton trade={trade} />
                <span className="text-text-2 block text-xs">{trade.setup}</span>
              </TableCell>
              <TableCell>
                <Side trade={trade} />
                <span className="text-text-2 block font-mono text-xs">{trade.quantity}</span>
                <ModeBadge mode={trade.mode} />
              </TableCell>
              <TableCell className="whitespace-nowrap">
                <span className="font-mono">{price(trade.entry_price)}</span>
                <span className="text-text-2 block text-xs">
                  {trade.opened_at ? dayTimeText(trade.opened_at) : null}
                </span>
              </TableCell>
              <TableCell className="whitespace-nowrap">
                <span className="font-mono">{price(trade.exit_price)}</span>
                <span className="text-text-2 block text-xs">
                  {trade.closed_at
                    ? `${EXITS[trade.exit_reason ?? ''] ?? trade.exit_reason ?? 'Closed'}, ${dayTimeText(trade.closed_at)}`
                    : 'Still open'}
                </span>
              </TableCell>
              <TableCell className={cn('text-right font-mono', signTone(trade.money))}>
                {priceText(trade.money)}
                <span className="text-text-2 block text-xs">
                  {priceText(trade.charges)} charges
                </span>
              </TableCell>
              <TableCell className="min-w-44 whitespace-normal">
                {/* A closed trade's last note was about watching it, which is over. */}
                {trade.status === 'closed' ? null : trade.note}
                <Why trade={trade} />
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </Section>
  )
}
