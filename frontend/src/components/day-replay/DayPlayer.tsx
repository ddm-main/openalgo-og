import { useQueries } from '@tanstack/react-query'
import { Pause, Play, RotateCcw, SkipForward, StepForward } from 'lucide-react'
import { type ReactNode, useEffect, useState } from 'react'
import {
  type ReplayEvent,
  type SetupResult,
  TESTS_KEY,
  type TestResult,
  tradeSetupsApi,
} from '@/api/trade-setups'
import { BAND_BUTTON, BOOK_TABLE, signTone } from '@/components/books-a/bookStyles'
import { Problem, Section } from '@/components/stock-trading/Section'
import { priceText, rupees, timeText } from '@/components/trade-desk/format'
import { DAY_ENDS, EXITS, MISSED } from '@/components/trade-desk/words'
import { FIELD } from '@/components/trade-setups/SettingField'
import { Button } from '@/components/ui/button'
import { NativeSelect } from '@/components/ui/native-select'
import { Segmented } from '@/components/ui/segmented'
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
import {
  type Account,
  accountAt,
  eventsBy,
  eventsOf,
  type HeldTrade,
  momentAt,
  stepsIn,
  stepsToNext,
  type Timeline,
  tradesOf,
} from './playback'
import { ReplayChart } from './ReplayChart'

/** Market seconds played each second, or days. */
const SPEEDS = ['1', '10', '60', '300']
const DAY_SPEEDS = ['1', '2', '5']

const clockText = (seconds: number): string => timeText(new Date(seconds * 1000).toISOString())

const dateText = new Intl.DateTimeFormat('en-IN', {
  day: 'numeric',
  month: 'short',
  timeZone: 'Asia/Kolkata',
})
const dayText = (seconds: number): string => dateText.format(new Date(seconds * 1000))

const sideText = (side: 'buy' | 'sell'): string => (side === 'buy' ? 'Buy' : 'Sell')

/** What happened and why, in a trader's words. */
function wordsFor(event: ReplayEvent): { what: string; why: string } {
  switch (event.kind) {
    case 'watching':
      return { what: 'Watching', why: event.symbols.join(', ') }
    case 'opened':
      return {
        what: `${sideText(event.side)} ${event.quantity} at ${priceText(event.price)}`,
        why: `${event.why}. ${rupees.format(event.price * event.quantity)} used`,
      }
    case 'more':
      return {
        what: `${sideText(event.side)} ${event.quantity} more at ${priceText(event.price)}`,
        why: `The trade is winning and its entry rules still agree. ${rupees.format(event.price * event.quantity)} used`,
      }
    case 'part':
    case 'closed': {
      const reason = EXITS[event.reason] ?? event.reason
      const verb = event.kind === 'part' ? 'Closed part,' : 'Closed'
      const made =
        event.net === null
          ? ''
          : `. ${event.net < 0 ? 'Lost' : 'Made'} ${rupees.format(Math.abs(event.net))} after charges`
      return {
        what: `${verb} ${event.quantity} at ${priceText(event.price)}`,
        why: `${reason}${made}`,
      }
    }
    case 'skipped':
      if (event.reason === 'no_money_to_add') {
        return {
          what: 'Nothing more bought',
          why: 'The trade is winning, but the money you allow leaves no room',
        }
      }
      return {
        what: `${sideText(event.side)} signal not traded`,
        why: `${MISSED[event.reason] ?? event.reason}. The signal: ${event.why || 'none kept'}`,
      }
    case 'ended':
      return { what: 'No more new trades', why: DAY_ENDS[event.reason] ?? event.reason }
  }
}

function Decisions({ events, byDay }: { events: ReplayEvent[]; byDay: boolean }) {
  if (events.length === 0) {
    return <p className={cn('text-text-2 py-3 text-sm', INSET)}>Nothing has happened yet.</p>
  }
  // One minute can hold several events of one stock, so a row is its place in the day.
  const rows = events.map((event, place) => ({ event, id: `${event.time}-${place}` })).reverse()
  return (
    <div className="max-h-96 overflow-y-auto">
      <Table className={BOOK_TABLE} aria-label="Decisions">
        <TableHeader>
          <TableRow>
            <TableHead>{byDay ? 'Day' : 'Time'}</TableHead>
            <TableHead>Symbol</TableHead>
            <TableHead>Decision</TableHead>
            <TableHead>Reason</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map(({ event, id }) => {
            const { what, why } = wordsFor(event)
            return (
              <TableRow key={id}>
                <TableCell className="font-mono whitespace-nowrap">
                  {byDay ? dayText(event.time) : clockText(event.time)}
                </TableCell>
                <TableCell className="font-medium">
                  {'symbol' in event ? event.symbol : null}
                  {event.setup ? (
                    <span className="text-text-2 block text-xs font-normal">{event.setup}</span>
                  ) : null}
                </TableCell>
                <TableCell className="whitespace-nowrap">{what}</TableCell>
                <TableCell className="min-w-64 whitespace-normal">{why}</TableCell>
              </TableRow>
            )
          })}
        </TableBody>
      </Table>
    </div>
  )
}

function OpenNow({ held }: { held: HeldTrade[] }) {
  if (held.length === 0) {
    return <p className={cn('text-text-2 py-3 text-sm', INSET)}>No trades are open.</p>
  }
  return (
    <Table className={BOOK_TABLE} aria-label="Open trades">
      <TableHeader>
        <TableRow>
          <TableHead>Symbol</TableHead>
          <TableHead>Side</TableHead>
          <TableHead className="text-right">Quantity</TableHead>
          <TableHead className="text-right">Entry</TableHead>
          <TableHead className="text-right">Now</TableHead>
          <TableHead className="text-right">Before charges (₹)</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {held.map(({ trade, quantity, average, price, gain }) => (
          <TableRow key={`${trade.setup ?? ''}-${trade.symbol}-${trade.entry_time}`}>
            <TableCell className="font-medium">{trade.symbol}</TableCell>
            <TableCell>{sideText(trade.side)}</TableCell>
            <TableCell className="text-right font-mono">{quantity}</TableCell>
            <TableCell className="text-right font-mono">{priceText(average)}</TableCell>
            <TableCell className="text-right font-mono">
              {price === null ? MISSING : priceText(price)}
            </TableCell>
            <TableCell className={cn('text-right font-mono', gain === null ? '' : signTone(gain))}>
              {gain === null ? MISSING : priceText(gain)}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

function Money({
  account,
  limits,
}: {
  account: Account
  limits: NonNullable<TestResult['account']>
}) {
  const figures: [string, ReactNode][] = [
    ['Closed trades, after charges', <Signed key="made" value={account.made} />],
    ['Open trades, before charges', <Signed key="open" value={account.open} />],
    ['Money in trades', rupees.format(account.used)],
    ['Money free', rupees.format(limits.money - account.used)],
    ['Open trades', `${account.held.length} of ${limits.most_open}`],
    ['Closed trades', account.closed.length],
  ]
  return (
    <dl className={cn('flex flex-wrap gap-x-8 gap-y-3 border-b py-3', RULE_LINE, INSET)}>
      {figures.map(([label, value]) => (
        <div key={label}>
          <dt className={MICRO}>{label}</dt>
          <dd className="font-mono text-sm">{value}</dd>
        </div>
      ))}
    </dl>
  )
}

function Signed({ value }: { value: number | null }) {
  return value === null ? MISSING : <span className={signTone(value)}>{rupees.format(value)}</span>
}

/** Plays a tested day back a minute at a time, or a swing test a day at a time. */
export function DayPlayer({
  testId,
  line,
  result,
  limits,
}: {
  testId: number
  line: Timeline
  result: SetupResult
  limits: NonNullable<TestResult['account']>
}) {
  const { byDay } = line
  const [steps, setSteps] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState(byDay ? '1' : '60')
  const [picked, setPicked] = useState<string | null>(null)

  const all = stepsIn(line)
  const lastDay = line.days[line.days.length - 1]
  const events = eventsOf(result, line)
  const trades = tradesOf(result.trades, line)
  const watched = [
    ...new Set(events.flatMap((event) => (event.kind === 'watching' ? event.symbols : []))),
  ]
  const over = steps >= all
  const clock = momentAt(line, steps)
  // A day is over at its close, before the next one begins.
  const clockShown = byDay ? dayText(steps === 0 ? clock : clock - 86_400) : clockText(clock)
  const seen = eventsBy(events, clock)

  useEffect(() => {
    if (!playing || over) return
    const timer = setInterval(
      () => setSteps((shown) => Math.min(all, shown + 1)),
      (byDay ? 1_000 : 60_000) / Number(speed)
    )
    return () => clearInterval(timer)
  }, [playing, over, speed, all, byDay])

  // The chart follows the latest trade until the trader picks a stock.
  const followed = seen.flatMap((event) =>
    event.kind === 'opened' || event.kind === 'closed' ? [event.symbol] : []
  )
  const following = followed.at(-1) ?? watched[0]
  const symbol = picked ?? following
  const symbols = [
    ...new Set([...trades.map((trade) => trade.symbol), ...(symbol ? [symbol] : [])]),
  ]
  const queries = useQueries({
    queries: symbols.map((name) => ({
      queryKey: [...TESTS_KEY, testId, 'prices', lastDay, name],
      queryFn: () => tradeSetupsApi.dayPrices(testId, lastDay, name),
      staleTime: Number.POSITIVE_INFINITY,
    })),
  })
  const pricesOf = (name: string) => queries[symbols.indexOf(name)]?.data
  const failure = queries.find((query) => query.isError)?.error
  const account = accountAt(trades, pricesOf, clock)
  const prices = symbol ? pricesOf(symbol) : undefined

  const pauseAt = (at: number) => {
    setPlaying(false)
    setSteps(at)
  }
  return (
    <>
      <Section title={byDay ? 'Play the days' : 'Play the day'}>
        <div className={cn('flex flex-wrap items-center gap-2 border-b py-3', RULE_LINE, INSET)}>
          <Button
            className={BAND_BUTTON}
            disabled={over}
            onClick={() => setPlaying((before) => !before)}
          >
            {playing && !over ? <Pause /> : <Play />}
            {playing && !over ? 'Pause' : 'Play'}
          </Button>
          <Button
            variant="outline"
            className={BAND_BUTTON}
            disabled={over}
            onClick={() => pauseAt(Math.min(all, steps + 1))}
          >
            <StepForward />
            {byDay ? 'Next day' : 'Next candle'}
          </Button>
          <Button
            variant="outline"
            className={BAND_BUTTON}
            disabled={over}
            onClick={() => pauseAt(stepsToNext(events, line, steps))}
          >
            <SkipForward />
            Next decision
          </Button>
          <Button
            variant="outline"
            className={BAND_BUTTON}
            disabled={steps === 0}
            onClick={() => pauseAt(0)}
          >
            <RotateCcw />
            Start again
          </Button>
          <Segmented
            aria-label="Speed"
            value={speed}
            options={(byDay ? DAY_SPEEDS : SPEEDS).map((value) => ({
              value,
              label: byDay ? `${value} a second` : `${value}x`,
            }))}
            onValueChange={setSpeed}
          />
          <input
            type="range"
            aria-label={byDay ? 'Day' : 'Time of day'}
            aria-valuetext={clockShown}
            className="accent-brand h-4 min-w-40 flex-1"
            min={0}
            max={all}
            value={steps}
            onChange={(event) => pauseAt(Number(event.target.value))}
          />
          <output className="w-20 text-right font-mono text-sm">{clockShown}</output>
        </div>
        <Money account={account} limits={limits} />
        {failure ? (
          <Problem>{wordsOf(failure, 'The prices could not be loaded. Reload the page.')}</Problem>
        ) : null}
        <div className={cn('flex items-center gap-2 pt-3', INSET)}>
          <NativeSelect
            aria-label="Symbol on the chart"
            className={cn(FIELD, 'w-auto')}
            value={picked ?? ''}
            onChange={(event) => setPicked(event.target.value || null)}
          >
            <option value="">The latest trade{following ? ` (${following})` : ''}</option>
            {watched.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </NativeSelect>
        </div>
        {symbol && prices ? (
          <ReplayChart
            symbol={symbol}
            prices={prices}
            trades={trades.filter((trade) => trade.symbol === symbol)}
            clock={clock}
            byDay={byDay}
          />
        ) : null}
      </Section>
      <Section title="Open now">
        <OpenNow held={account.held} />
      </Section>
      <Section
        title="Decisions"
        detail={`Newest first. Each is known once its ${byDay ? 'day' : 'minute'} has closed.`}
      >
        <Decisions events={seen} byDay={byDay} />
      </Section>
    </>
  )
}
