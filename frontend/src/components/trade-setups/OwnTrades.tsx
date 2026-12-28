import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { DESK_KEY, type Study, type TradeMode, tradeDeskApi } from '@/api/trade-desk'
import type { SavedSetup, SetupKind } from '@/api/trade-setups'
import { BAND_BUTTON, BOOK_TABLE } from '@/components/books-a/bookStyles'
import { DayPicker } from '@/components/stock-trading/DayPicker'
import { fullDayText } from '@/components/stock-trading/dates'
import { FigureBand, Money, Won } from '@/components/stock-trading/FigureBand'
import { Loading, Problem, Section } from '@/components/stock-trading/Section'
import { ChartSheet } from '@/components/trade-desk/ChartSheet'
import { priceText, rupees, timeText } from '@/components/trade-desk/format'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Segmented } from '@/components/ui/segmented'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { INSET, RULE_LINE } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { LessonTable, StudiedTrades } from './StudiedTrades'

const MODES = [
  { value: 'sandbox', label: 'Sandbox' },
  { value: 'live', label: 'Live' },
]
/** More signals than this are behind a button. */
const FIRST_SIGNALS = 10

function Untraded({
  signals,
  setup,
}: {
  signals: NonNullable<Study['untraded']>
  setup: SavedSetup
}) {
  const [all, setAll] = useState(false)
  if (signals.length === 0) return null
  return (
    <Section
      title="Signals that were not traded"
      detail={`${signals.length} ${signals.length === 1 ? 'signal' : 'signals'} on the stocks this strategy watched.`}
      actions={
        signals.length > FIRST_SIGNALS ? (
          <Button variant="outline" className={BAND_BUTTON} onClick={() => setAll(!all)}>
            {all ? 'Show fewer' : 'Show all'}
          </Button>
        ) : null
      }
    >
      <Table className={BOOK_TABLE} aria-label="Signals that were not traded">
        <TableHeader>
          <TableRow>
            <TableHead>Symbol</TableHead>
            <TableHead>Signal</TableHead>
            <TableHead className="text-right">Price</TableHead>
            <TableHead>Why it was not traded</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {(all ? signals : signals.slice(0, FIRST_SIGNALS)).map((signal) => (
            <TableRow key={`${signal.symbol}-${signal.at}-${signal.side}`}>
              <TableCell>
                <ChartSheet
                  symbol={signal.symbol}
                  signalSymbol={signal.symbol}
                  setupId={setup.id}
                  setupName={setup.name}
                  at={new Date(signal.at)}
                />
              </TableCell>
              <TableCell className="whitespace-nowrap">
                <Badge
                  variant="outline"
                  className={signal.side === 'buy' ? 'text-buy' : 'text-sell'}
                >
                  {signal.side === 'buy' ? 'Buy' : 'Sell'}
                </Badge>{' '}
                {timeText(signal.at)}
              </TableCell>
              <TableCell className="text-right font-mono">{priceText(signal.price)}</TableCell>
              <TableCell className="whitespace-normal">{signal.said}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </Section>
  )
}

function Shown({ study, setup, when }: { study: Study; setup: SavedSetup; when: string }) {
  const { trades, lessons, suggestions, untraded } = study
  const sum = (of: 'net' | 'charges') => trades.reduce((total, trade) => total + trade[of], 0)
  return (
    <>
      {trades.length > 0 ? (
        <>
          <FigureBand
            label="Its own trades"
            figures={[
              { label: 'Profit after charges', value: <Money value={sum('net')} /> },
              {
                label: 'Trades won',
                value: (
                  <Won wins={trades.filter((each) => each.net > 0).length} trades={trades.length} />
                ),
              },
              { label: 'Charges', value: rupees.format(sum('charges')) },
            ]}
          />
          <LessonTable lessons={lessons} />
          <StudiedTrades trades={trades} setup={setup} />
        </>
      ) : (
        <p className={cn('text-text-2 border-b py-3 text-sm', RULE_LINE, INSET)}>
          No trade closed {when}.
        </p>
      )}
      {untraded ? <Untraded signals={untraded} setup={setup} /> : null}
      {suggestions.length > 0 ? (
        <Section
          title="What could be changed"
          detail="Ideas from these trades. Find improvements below tests them on past days first."
        >
          <ul className={cn('flex flex-col gap-2 py-3 text-sm', INSET)}>
            {suggestions.map((idea) => (
              <li key={idea.title}>
                <span className="font-medium">{idea.title}</span>
                <span className="text-text-2 block">{idea.because}</span>
              </li>
            ))}
          </ul>
        </Section>
      ) : null}
    </>
  )
}

/** Why the strategy's own trades went as they did: today's, until another day is chosen. */
export function OwnTrades({
  setup,
  kind,
  today,
}: {
  setup: SavedSetup
  kind: SetupKind
  /** YYYY-MM-DD. */
  today: string
}) {
  const [mode, setMode] = useState<TradeMode>('sandbox')
  /** The day looked at, or null for every day. */
  const [day, setDay] = useState<string | null>(today)
  const study = useQuery({
    queryKey: [...DESK_KEY, 'study', setup.id, mode, day],
    queryFn: () => tradeDeskApi.study(setup.id, mode, day),
  })
  return (
    <Section
      title="Its own trades"
      actions={
        <div className="flex flex-wrap items-center gap-2">
          <Segmented
            aria-label="Trades in"
            value={mode}
            options={MODES}
            onValueChange={(value) => setMode(value === 'live' ? 'live' : 'sandbox')}
          />
          <DayPicker
            kind={kind === 'option' ? null : kind}
            value={day ?? today}
            today={today}
            onChange={setDay}
          />
          <Button
            variant="outline"
            className={BAND_BUTTON}
            aria-pressed={day === null}
            onClick={() => setDay(day === null ? today : null)}
          >
            {day === null ? 'Only today' : 'All days'}
          </Button>
        </div>
      }
    >
      {study.isError ? (
        <Problem>
          {wordsOf(study.error, 'The trades could not be read. Try again in a minute.')}
        </Problem>
      ) : null}
      {study.data ? (
        <Shown
          study={study.data}
          setup={setup}
          when={day === null ? 'yet' : day === today ? 'today' : `on ${fullDayText(day)}`}
        />
      ) : study.isError ? null : (
        <Loading>Looking at each trade and signal</Loading>
      )}
    </Section>
  )
}
