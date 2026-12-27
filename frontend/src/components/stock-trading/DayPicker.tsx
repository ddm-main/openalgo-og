import { useQueries, useQueryClient } from '@tanstack/react-query'
import { CalendarDays, ChevronLeft, ChevronRight } from 'lucide-react'
import { useState } from 'react'
import { DAYS_KEY, type ListKind, stockTradingApi } from '@/api/stock-trading'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { cn } from '@/lib/utils'
import { dayText, monthOf, shiftMonth } from './dates'
import { type CalendarDay, MonthCalendar } from './MonthCalendar'

const MONTHS_KEY = [...DAYS_KEY, 'month'] as const

/** The trading days of some months, the oldest first, with how many stocks each lists. */
function useTradingDays(kind: ListKind, months: string[]) {
  return useQueries({
    queries: months.map((month) => ({
      queryKey: [...MONTHS_KEY, kind, month],
      queryFn: () => stockTradingApi.days(kind, month),
    })),
    combine: (results) => results.flatMap((result) => result.data ?? []),
  })
}

/** The day being looked at: one step back or on, or any trading day from a calendar. */
export function DayPicker({
  kind,
  value,
  today,
  onChange,
}: {
  /** Whose lists the calendar counts, or null for the trading days alone. */
  kind: ListKind | null
  value: string
  today: string
  onChange: (date: string) => void
}) {
  const queryClient = useQueryClient()
  const [open, setOpen] = useState(false)
  const [month, setMonth] = useState(monthOf(value))
  const latest = monthOf(today)
  const around = [-1, 0, 1]
    .map((by) => shiftMonth(monthOf(value), by))
    .filter((each) => each <= latest)
  const near = useTradingDays(kind ?? 'stock', around)
  const shown = useTradingDays(kind ?? 'stock', [month])
  const before = near.filter((day) => day.date < value).at(-1)?.date
  const after = near.find((day) => day.date > value)?.date
  const days = new Map<string, CalendarDay>(
    shown.map(({ date, listed }) => [
      date,
      listed === null || kind === null ? {} : { note: listed, said: `${listed} stocks listed` },
    ])
  )
  return (
    <div className="flex items-center gap-1">
      <Button
        variant="outline"
        size="icon"
        className={cn(BAND_BUTTON, 'w-11 md:w-9 xl:w-8')}
        aria-label="Trading day before"
        disabled={!before}
        onClick={() => before && onChange(before)}
      >
        <ChevronLeft aria-hidden />
      </Button>
      <Popover
        open={open}
        onOpenChange={(next) => {
          if (next) {
            setMonth(monthOf(value))
            // A list can have been made since these were read.
            void queryClient.invalidateQueries({ queryKey: MONTHS_KEY })
          }
          setOpen(next)
        }}
      >
        <PopoverTrigger asChild>
          <Button variant="outline" className={cn(BAND_BUTTON, 'min-w-44')}>
            <CalendarDays aria-hidden />
            {dayText(value)}
          </Button>
        </PopoverTrigger>
        <PopoverContent align="start" className="w-80">
          <MonthCalendar
            label="Choose a day"
            month={month}
            days={days}
            selected={value}
            last={latest}
            roomy
            onMonth={setMonth}
            onSelect={(date) => {
              onChange(date)
              setOpen(false)
            }}
          />
        </PopoverContent>
      </Popover>
      <Button
        variant="outline"
        size="icon"
        className={cn(BAND_BUTTON, 'w-11 md:w-9 xl:w-8')}
        aria-label="Trading day after"
        disabled={!after}
        onClick={() => after && onChange(after)}
      >
        <ChevronRight aria-hidden />
      </Button>
    </div>
  )
}
