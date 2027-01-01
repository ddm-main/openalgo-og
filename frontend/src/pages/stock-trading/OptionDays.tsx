import { useQuery } from '@tanstack/react-query'
import { SlidersHorizontal } from 'lucide-react'
import { Link } from 'react-router'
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
import type { BandFigure } from '@/components/stock-trading/FigureBand'
import { Loading, Problem } from '@/components/stock-trading/Section'
import { useDayTrades } from '@/components/stock-trading/useDayTrades'
import { useShownDay } from '@/components/stock-trading/useShownDay'
import { priceText } from '@/components/trade-desk/format'
import { ReadyLine } from '@/components/trade-desk/ReadyLine'
import { StartFresh } from '@/components/trade-desk/StartFresh'
import { Button } from '@/components/ui/button'
import { PageHeader } from '@/components/ui/page-header'
import { INSET, MISSING, RULE_LINE } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'

const TITLE = 'Option days'
const OPTION: SetupKind[] = ['option']
/** Today's index prices, and whether a new day has begun. */
const LIVE_MS = 60_000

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

function Day({ date, isToday }: { date: string; isToday: boolean }) {
  const { traded, error } = useDayTrades(OPTION, date, isToday)
  const indexes = useQuery({
    queryKey: indexesKey(date),
    queryFn: () => tradeSetupsApi.indexes(date),
    refetchInterval: isToday ? LIVE_MS : false,
  })
  if (!traded) {
    return error ? (
      <Problem>{wordsOf(error, 'This day could not be loaded. Reload the page.')}</Problem>
    ) : (
      <Loading>Loading the day</Loading>
    )
  }
  const problem = indexes.isError
    ? wordsOf(indexes.error, 'The index prices could not be loaded. Reload the page.')
    : indexes.data?.problem
  return (
    <>
      <DaySummary traded={traded} first={(indexes.data?.indexes ?? []).map(indexFigure)} />
      {problem ? <Problem>{problem}</Problem> : null}
      <DayTrades section="option" date={date} over={!isToday} traded={traded} />
    </>
  )
}

function OptionDaysDesk({
  now,
}: {
  now: { today: string; trading_day: boolean; last_trading_day: string }
}) {
  const [date, setDate] = useShownDay(now)
  return (
    <>
      <div className={cn('flex flex-wrap items-center gap-2 border-b py-3', RULE_LINE, INSET)}>
        <DayPicker value={date} today={now.today} onChange={setDate} />
        {now.trading_day && date !== now.today ? (
          <Button variant="outline" className={BAND_BUTTON} onClick={() => setDate(null)}>
            Today
          </Button>
        ) : null}
        <div className="ml-auto">
          <StartFresh />
        </div>
      </div>
      {date === now.today || !now.trading_day ? (
        <ReadyLine kinds={OPTION} section="option" />
      ) : null}
      <Day key={date} date={date} isToday={date === now.today} />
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
      <PageHeader
        title={TITLE}
        actions={
          <Button variant="outline" className={BAND_BUTTON} asChild>
            <Link to="/option-trading/setups">
              <SlidersHorizontal aria-hidden />
              Configure
            </Link>
          </Button>
        }
      />
      {query.data ? (
        <OptionDaysDesk now={query.data} />
      ) : query.isError ? (
        <Problem>
          {wordsOf(query.error, 'Option Days could not be loaded. Reload the page.')}
        </Problem>
      ) : (
        <Loading>Loading the day</Loading>
      )}
    </div>
  )
}
