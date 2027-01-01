import { useQuery } from '@tanstack/react-query'
import { CirclePlay } from 'lucide-react'
import { type Desk, deskKey, tradeDeskApi } from '@/api/trade-desk'
import {
  type IndexMove,
  indexesKey,
  type SetupKind,
  TODAY_KEY,
  tradeSetupsApi,
} from '@/api/trade-setups'
import { BAND_BUTTON, signTone } from '@/components/books-a/bookStyles'
import { DayPicker } from '@/components/stock-trading/DayPicker'
import { DaySummary, DayTrades } from '@/components/stock-trading/DayTrades'
import { DownloadButton } from '@/components/stock-trading/DownloadButton'
import { saveDeskTrades } from '@/components/stock-trading/downloads'
import type { BandFigure } from '@/components/stock-trading/FigureBand'
import { Loading, Problem } from '@/components/stock-trading/Section'
import { useDayTrades } from '@/components/stock-trading/useDayTrades'
import { useShownDay } from '@/components/stock-trading/useShownDay'
import { DeskSettingsPanel } from '@/components/trade-desk/DeskSettingsPanel'
import { ClosedTrades, OpenTrades } from '@/components/trade-desk/DeskTrades'
import { priceText } from '@/components/trade-desk/format'
import { ReadyLine } from '@/components/trade-desk/ReadyLine'
import { StartFresh } from '@/components/trade-desk/StartFresh'
import { TodayInShort, WhatHappened } from '@/components/trade-desk/TodayParts'
import { Button } from '@/components/ui/button'
import { EmptyState } from '@/components/ui/empty-state'
import { INSET, MISSING, RULE_LINE } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'

const OPTION: SetupKind[] = ['option']
/** Today's index prices, and whether a new day has begun. */
const LIVE_MS = 60_000
/** While a trade is open the page looks every few seconds, else now and then. */
const BUSY_MS = 3_000
const IDLE_MS = 30_000

/** An index beside the day's figures: where it closed, and how far it moved. */
function indexFigure(move: IndexMove): BandFigure {
  const { index, close, previous_close, high, low } = move
  if (close === null) return { label: index, value: MISSING }
  const moved = previous_close === null ? null : (close / previous_close - 1) * 100
  const range = high === null || low === null ? '' : `${priceText(low)} to ${priceText(high)}`
  return {
    label: index,
    value: priceText(close),
    note: (
      <span className="flex gap-x-2 font-mono">
        {moved === null ? null : (
          <span className={signTone(moved)}>
            {moved > 0 ? '+' : ''}
            {moved.toFixed(2)}%
          </span>
        )}
        {range ? <span>{range}</span> : null}
      </span>
    ),
  }
}

/** How the indexes moved that day, with why a price is missing. */
function useIndexes(date: string, isToday: boolean) {
  const { data, error, isError } = useQuery({
    queryKey: indexesKey(date),
    queryFn: () => tradeSetupsApi.indexes(date),
    refetchInterval: isToday ? LIVE_MS : false,
  })
  return {
    figures: (data?.indexes ?? []).map(indexFigure),
    problem: isError
      ? wordsOf(error, 'The index prices could not be loaded. Reload the page.')
      : data?.problem,
  }
}

interface DayProps {
  date: string
  desk: Desk
  /** Whether what is still held shows on this day, because the market is closed. */
  holds: boolean
}

/** Today: what is held, and what was closed. */
function Now({ date, desk }: DayProps) {
  const { figures, problem } = useIndexes(date, true)
  return (
    <>
      <TodayInShort desk={desk} section="option" first={figures} />
      {problem ? <Problem>{problem}</Problem> : null}
      {desk.open.length > 0 ? <OpenTrades trades={desk.open} pricedAt={desk.priced_at} /> : null}
      {desk.closed.length > 0 ? (
        <ClosedTrades
          trades={desk.closed}
          actions={
            <DownloadButton
              what="the trades"
              onSave={() => saveDeskTrades(`option-trades-${date}`, desk.closed)}
            />
          }
        />
      ) : null}
      {desk.runs.length > 0 && desk.open.length + desk.closed.length === 0 ? (
        <EmptyState
          icon={CirclePlay}
          title="No option was traded yet today"
          description="Trades show here as your running strategies make them."
        />
      ) : null}
      <WhatHappened desk={desk} />
    </>
  )
}

/** A day that is over: how the indexes moved, and what was traded or would have been. */
function Earlier({ date, desk, holds }: DayProps) {
  const { traded, error } = useDayTrades(OPTION, date, false)
  const { figures, problem } = useIndexes(date, false)
  if (!traded) {
    return error ? (
      <Problem>{wordsOf(error, 'This day could not be loaded. Reload the page.')}</Problem>
    ) : (
      <Loading>Loading the day</Loading>
    )
  }
  return (
    <>
      <DaySummary traded={traded} first={figures} />
      {problem ? <Problem>{problem}</Problem> : null}
      {holds && desk.open.length > 0 ? (
        <OpenTrades trades={desk.open} pricedAt={desk.priced_at} />
      ) : null}
      <DayTrades section="option" date={date} traded={traded} />
    </>
  )
}

/** The page once the calendar is here. */
function OptionDaysDesk({
  now,
}: {
  now: { today: string; trading_day: boolean; last_trading_day: string }
}) {
  const [date, setDate] = useShownDay(now)
  const desk = useQuery({
    queryKey: deskKey(OPTION),
    queryFn: () => tradeDeskApi.desk(OPTION),
    refetchInterval: ({ state: { data } }) => (data?.open.length ? BUSY_MS : IDLE_MS),
  })
  const Shown = date === now.today ? Now : Earlier
  return (
    <>
      <div className={cn('flex flex-wrap items-center gap-2 border-b py-3', RULE_LINE, INSET)}>
        <DayPicker value={date} today={now.today} onChange={setDate} />
        {now.trading_day && date !== now.today ? (
          <Button variant="outline" className={BAND_BUTTON} onClick={() => setDate(null)}>
            Today
          </Button>
        ) : null}
        <div className="ml-auto flex items-center gap-2">
          <StartFresh />
          <DeskSettingsPanel />
        </div>
      </div>
      {date === now.today || !now.trading_day ? (
        <ReadyLine kinds={OPTION} section="option" />
      ) : null}
      {desk.isError ? (
        <Problem>
          {desk.data
            ? 'What you see may be old, because the last update failed. OpenAlgo keeps managing your trades while it runs.'
            : wordsOf(desk.error, 'This day could not be loaded. Reload the page.')}
        </Problem>
      ) : null}
      {desk.data ? (
        <Shown
          key={date}
          date={date}
          desk={desk.data}
          holds={!now.trading_day && date === now.last_trading_day}
        />
      ) : desk.isError ? null : (
        <Loading>Loading the day</Loading>
      )}
    </>
  )
}

/** One day of the option strategies: the index, the options bought and what they made. */
export default function OptionDays() {
  const query = useQuery({
    queryKey: TODAY_KEY,
    queryFn: tradeSetupsApi.today,
    refetchInterval: LIVE_MS,
  })
  return (
    <div data-page-flush className="flex min-w-0 flex-col">
      {/* The top bar shows the page's name; this is its heading for a screen reader. */}
      <h1 className="sr-only">Today</h1>
      {query.data ? (
        <OptionDaysDesk now={query.data} />
      ) : query.isError ? (
        <Problem>{wordsOf(query.error, 'The page could not be loaded. Reload it.')}</Problem>
      ) : (
        <Loading>Loading the day</Loading>
      )}
    </div>
  )
}
