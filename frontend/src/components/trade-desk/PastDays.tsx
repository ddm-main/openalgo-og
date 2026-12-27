import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { DESK_KEY, type TradeMode, tradeDeskApi } from '@/api/trade-desk'
import type { SetupKind } from '@/api/trade-setups'
import { fullDayText, monthOf } from '@/components/stock-trading/dates'
import { ResultCalendar } from '@/components/stock-trading/ResultCalendar'
import { Problem, Section } from '@/components/stock-trading/Section'
import { Segmented } from '@/components/ui/segmented'
import { INSET } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { ClosedTrades } from './DeskTrades'

const istDay = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' })

const MODES = [
  { value: 'sandbox', label: 'Sandbox' },
  { value: 'live', label: 'Live' },
]

/** What each day of a month made, in Sandbox or in Live, and the chosen day's trades. */
export function PastDays({ kinds }: { kinds: SetupKind[] }) {
  const thisMonth = monthOf(istDay.format(new Date()))
  const [mode, setMode] = useState<TradeMode>('sandbox')
  const [month, setMonth] = useState(thisMonth)
  const [day, setDay] = useState<string | null>(null)
  const days = useQuery({
    queryKey: [...DESK_KEY, 'days', ...kinds, month],
    queryFn: () => tradeDeskApi.days(kinds, month),
  })
  const trades = useQuery({
    queryKey: [...DESK_KEY, 'day', ...kinds, day],
    queryFn: () => (day ? tradeDeskApi.day(kinds, day) : []),
    enabled: day !== null,
  })
  const results = days.data?.filter((each) => each.mode === mode) ?? []
  const own = trades.data?.filter((trade) => trade.mode === mode) ?? []
  const error = days.error ?? trades.error
  return (
    <Section
      title="Result of each day"
      actions={
        <Segmented
          aria-label="Results in"
          value={mode}
          options={MODES}
          onValueChange={(value) => {
            setMode(value === 'live' ? 'live' : 'sandbox')
            setDay(null)
          }}
        />
      }
    >
      {error ? (
        <Problem>{wordsOf(error, 'The results could not be loaded. Reload the page.')}</Problem>
      ) : null}
      <ResultCalendar
        label="Days that traded"
        results={results}
        month={month}
        last={thisMonth}
        selected={day}
        onMonth={setMonth}
        onSelect={setDay}
      >
        {day && own.length > 0 ? (
          <ClosedTrades trades={own} title={fullDayText(day)} />
        ) : (
          <p className={cn('text-text-2 py-3 text-sm', INSET)}>
            {day
              ? null
              : results.length > 0
                ? 'Choose a day with a result to see its trades.'
                : `No trade closed in ${MODES.find((each) => each.value === mode)?.label} this month.`}
          </p>
        )}
      </ResultCalendar>
    </Section>
  )
}
