import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { DESK_KEY, type DeskTrade, deskKey, tradeDeskApi, type Watch } from '@/api/trade-desk'
import type { SetupKind } from '@/api/trade-setups'
import { BOOK_TABLE, signTone } from '@/components/books-a/bookStyles'
import { Problem } from '@/components/stock-trading/Section'
import { Badge } from '@/components/ui/badge'
import { NativeSelect } from '@/components/ui/native-select'
import { Spinner } from '@/components/ui/page-loader'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { INSET, MICRO, MISSING, RULE_LINE } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { dayTimeText, priceText, timeText } from './format'
import { lineToken, WatchChart } from './WatchChart'
import { EXITS } from './words'

/** A candle closes every few minutes, and a trade can open in between. */
const LOOK_AGAIN_MS = 15_000

type Side = 'buy' | 'sell'

/** What one side waits for, in a sentence, or null when the strategy cannot take it. */
function sideWords(watch: Watch, side: Side): string | null {
  const next = watch.next
  if (!next || !(side === 'buy' ? next.may_buy : next.may_sell)) return null
  const price = side === 'buy' ? next.buy_above : next.sell_below
  const [verb, beyond] = side === 'buy' ? ['Buys', 'above'] : ['Sells', 'below']
  const first = watch.conditions[0]
  if (price === null) {
    return first[side].met
      ? `The ${side} signal has already come: ${first[side].needs}. A new one comes only after it turns the other way and back.`
      : `No ${side} signal is near: ${first[side].needs} is needed, and the price would have to move a lot.`
  }
  const rest = watch.conditions.slice(1).some((rule) => !rule[side].met)
  return `${verb} if the next candle closes ${beyond} ${priceText(price)}${rest ? ' and the other rules agree' : ''}.`
}

/** What the strategy is doing with the stock, and what would make it trade. */
function waitingFor(watch: Watch): string[] {
  if (watch.trades.some((trade) => trade.opened_at && !trade.closed_at)) {
    return ['A trade is open. Its stop loss and target are drawn on the chart.']
  }
  if (!watch.next) {
    return [`No new trade can open now. This strategy takes trades until ${watch.last_entry}.`]
  }
  const words = [sideWords(watch, 'buy'), sideWords(watch, 'sell')].filter((each) => each !== null)
  if (!watch.listed_for) {
    return ["This stock is not on today's list, so the strategy does not trade it."]
  }
  if (watch.running.length === 0) {
    words.unshift('This strategy is not running, so it will not trade until you start it.')
  }
  if (watch.next.closes_at) {
    words.push(`The next candle closes at ${timeText(watch.next.closes_at)}.`)
  }
  return words
}

function Met({ rule, side }: { rule: Watch['conditions'][number]; side: Side }) {
  const { met, needs } = rule[side]
  return (
    <TableCell className="whitespace-normal">
      <Badge variant={met ? 'profit' : 'secondary'}>{met ? 'Yes' : 'No'}</Badge>
      <span className="text-text-2 block text-xs">{needs}</span>
    </TableCell>
  )
}

function Rules({ watch }: { watch: Watch }) {
  return (
    <Table className={BOOK_TABLE} aria-label="Entry rules now">
      <TableHeader>
        <TableRow>
          <TableHead>Entry rule</TableHead>
          <TableHead>At the last candle</TableHead>
          <TableHead>Right for a buy</TableHead>
          <TableHead>Right for a sell</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {watch.conditions.map((rule) => (
          <TableRow key={`${rule.label}-${rule.now}`}>
            <TableCell className="font-medium">
              {rule.label}
              <span className="text-text-2 block text-xs font-normal">
                {rule.starts ? 'Starts the trade' : 'Confirms it'}
              </span>
            </TableCell>
            <TableCell className="whitespace-normal">{rule.now || MISSING}</TableCell>
            <Met rule={rule} side="buy" />
            <Met rule={rule} side="sell" />
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

function Signals({ watch }: { watch: Watch }) {
  if (watch.signals.length === 0) {
    return (
      <p className={cn('text-text-2 py-3 text-sm', INSET)}>
        {watch.kind === 'swing'
          ? 'No signal came in the days shown.'
          : 'No signal came on this day.'}
      </p>
    )
  }
  return (
    <Table className={BOOK_TABLE} aria-label="Signals">
      <TableHeader>
        <TableRow>
          <TableHead>Signal</TableHead>
          <TableHead className="text-right">Price</TableHead>
          <TableHead>Why it came</TableHead>
          <TableHead>What happened</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {watch.signals.map((signal) => (
          <TableRow key={`${signal.time}-${signal.side}`}>
            <TableCell className="whitespace-nowrap">
              <Badge variant="outline" className={signal.side === 'buy' ? 'text-buy' : 'text-sell'}>
                {signal.side === 'buy' ? 'Buy' : 'Sell'}
              </Badge>
              <span className="text-text-2 block text-xs">{dayTimeText(signal.at)}</span>
            </TableCell>
            <TableCell className="text-right font-mono">{priceText(signal.price)}</TableCell>
            <TableCell className="whitespace-normal">{signal.why}</TableCell>
            <TableCell className="whitespace-normal">{signal.said}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

function Trades({ trades }: { trades: DeskTrade[] }) {
  const price = (value: number | null) => (value === null ? MISSING : priceText(value))
  return (
    <Table className={BOOK_TABLE} aria-label="Trades">
      <TableHeader>
        <TableRow>
          <TableHead>Trade</TableHead>
          <TableHead>Entry</TableHead>
          <TableHead>Exit</TableHead>
          <TableHead className="text-right">Profit (₹)</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {trades.map((trade) => (
          <TableRow key={trade.id}>
            <TableCell>
              {trade.action === 'BUY' ? 'Bought' : 'Sold'} {trade.quantity} {trade.symbol}
            </TableCell>
            <TableCell>
              <span className="font-mono">{price(trade.entry_price)}</span>
              <span className="text-text-2 block text-xs">
                {trade.opened_at ? dayTimeText(trade.opened_at) : 'Order sent'}
              </span>
            </TableCell>
            <TableCell>
              <span className="font-mono">{price(trade.exit_price)}</span>
              <span className="text-text-2 block text-xs">
                {trade.closed_at
                  ? `${EXITS[trade.exit_reason ?? ''] ?? 'Closed'}, ${dayTimeText(trade.closed_at)}`
                  : 'Still open'}
              </span>
            </TableCell>
            <TableCell className={cn('text-right font-mono', signTone(trade.money))}>
              {priceText(trade.money)}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

function Seen({ watch, isToday }: { watch: Watch; isToday: boolean }) {
  return (
    <>
      <WatchChart watch={watch} />
      <ul aria-label="Lines on the chart" className={cn('flex flex-wrap gap-x-4 py-2', INSET)}>
        {watch.lines.map((line, place) => (
          <li key={line.label} className="flex items-center gap-1.5 text-xs">
            <span
              aria-hidden
              className="h-0.5 w-4"
              style={{ background: `var(${lineToken(place)})` }}
            />
            {line.label}
          </li>
        ))}
      </ul>
      {isToday ? (
        <div className={cn('border-t py-3', RULE_LINE, INSET)}>
          <h3 className={MICRO}>What happens next</h3>
          {waitingFor(watch).map((words) => (
            <p key={words} className="text-sm">
              {words}
            </p>
          ))}
        </div>
      ) : null}
      {watch.trades.length > 0 ? <Trades trades={watch.trades} /> : null}
      <Signals watch={watch} />
      <Rules watch={watch} />
    </>
  )
}

/** A stock's chart as one strategy sees it. */
export function StrategyWatch({
  setupId,
  symbol,
  day,
}: {
  setupId: number
  symbol: string
  /** The day shown, YYYY-MM-DD; null for today, which is read again as prices move. */
  day: string | null
}) {
  const watch = useQuery({
    queryKey: [...DESK_KEY, 'watch', setupId, symbol, day],
    queryFn: () => tradeDeskApi.watch(setupId, symbol, day),
    refetchInterval: day === null ? LOOK_AGAIN_MS : false,
  })
  return (
    <section aria-label={`Chart of ${symbol}`}>
      {watch.isError ? (
        <Problem>
          {wordsOf(watch.error, 'The chart could not be loaded. Try again in a minute.')}
        </Problem>
      ) : null}
      {watch.data ? (
        <Seen watch={watch.data} isToday={day === null} />
      ) : watch.isError ? null : (
        <p className={cn('text-text-2 flex items-center gap-2 py-6 text-sm', INSET)}>
          <Spinner />
          Loading the chart
        </p>
      )}
    </section>
  )
}

/** The same with a choice of strategy; the first one running is shown at first. */
export function StockWatch({
  symbol,
  kinds,
  day,
}: {
  symbol: string
  kinds: SetupKind[]
  day: string | null
}) {
  const [chosen, setChosen] = useState<number | null>(null)
  const desk = useQuery({ queryKey: deskKey(kinds), queryFn: () => tradeDeskApi.desk(kinds) })
  if (!desk.data) {
    return desk.isError ? (
      <Problem>{wordsOf(desk.error, 'Your strategies could not be loaded. Try again.')}</Problem>
    ) : null
  }
  const { runs, setups } = desk.data
  const shown = chosen ?? runs[0]?.setup_id ?? setups[0]?.id
  if (shown === undefined) {
    return (
      <p className={cn('text-text-2 py-3 text-sm', INSET)}>
        Add a strategy to see when it would buy or sell this stock.
      </p>
    )
  }
  return (
    <>
      <div className={cn('flex items-center gap-2 pb-3', INSET)}>
        <label htmlFor="watch-strategy" className={MICRO}>
          Strategy
        </label>
        <NativeSelect
          id="watch-strategy"
          value={shown}
          onChange={(event) => setChosen(Number(event.target.value))}
        >
          {setups.map((setup) => (
            <option key={setup.id} value={setup.id}>
              {setup.name}
            </option>
          ))}
        </NativeSelect>
      </div>
      <StrategyWatch setupId={shown} symbol={symbol} day={day} />
    </>
  )
}
