import { ChevronLeft, ChevronRight } from 'lucide-react'
import type { ReactNode } from 'react'
import { Button } from '@/components/ui/button'
import { MICRO } from '@/lib/classes'
import { cn } from '@/lib/utils'
import { fullDayText, monthText, shiftMonth, weeksOf } from './dates'

const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

export interface CalendarDay {
  /** Drawn under the date. */
  note?: ReactNode
  /** The same in words, for a screen reader. */
  said?: string
}

/** A month of days to choose from. Only the days in `days` can be chosen. */
export function MonthCalendar({
  label,
  month,
  days,
  selected,
  first,
  last,
  roomy = false,
  onMonth,
  onSelect,
}: {
  label: string
  month: string
  days: ReadonlyMap<string, CalendarDay>
  selected: string | null
  /** The earliest and the latest month that can be shown. */
  first?: string
  last: string
  /** Taller days, with room for a figure in each. */
  roomy?: boolean
  onMonth: (month: string) => void
  onSelect: (date: string) => void
}) {
  return (
    <section aria-label={label}>
      <div className="flex items-center justify-between gap-2 pb-2">
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label="Earlier month"
          disabled={first !== undefined && month <= first}
          onClick={() => onMonth(shiftMonth(month, -1))}
        >
          <ChevronLeft aria-hidden />
        </Button>
        <span aria-live="polite" className="text-sm font-medium">
          {monthText(month)}
        </span>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label="Later month"
          disabled={month >= last}
          onClick={() => onMonth(shiftMonth(month, 1))}
        >
          <ChevronRight aria-hidden />
        </Button>
      </div>
      <table className="w-full table-fixed border-separate border-spacing-0.5">
        <thead>
          <tr>
            {WEEKDAYS.map((name) => (
              <th key={name} scope="col" className={cn(MICRO, 'pb-1 text-center')}>
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {weeksOf(month).map((week) => (
            <tr key={week.find(Boolean)}>
              {week.map((date, at) => {
                if (date === null) return <td key={WEEKDAYS[at]} />
                const day = days.get(date)
                const chosen = date === selected
                return (
                  <td key={date} className="p-0 text-center">
                    <button
                      type="button"
                      disabled={!day}
                      aria-pressed={chosen}
                      aria-label={[fullDayText(date), day?.said].filter(Boolean).join(', ')}
                      className={cn(
                        'focus-visible:outline-ring flex w-full flex-col items-center justify-center rounded-md text-sm focus-visible:outline-2 focus-visible:-outline-offset-2',
                        roomy ? 'h-14 gap-0.5' : 'h-10',
                        day ? 'hover:bg-raised' : 'text-text-3 opacity-60',
                        chosen && 'bg-primary text-primary-foreground hover:bg-primary'
                      )}
                      onClick={() => onSelect(date)}
                    >
                      <span className={cn('font-mono', roomy && 'text-xs')}>
                        {Number(date.slice(8))}
                      </span>
                      {day?.note ? (
                        <span
                          className={cn(
                            'max-w-full truncate font-mono text-xs leading-4',
                            chosen && '[&_*]:text-primary-foreground'
                          )}
                        >
                          {day.note}
                        </span>
                      ) : null}
                    </button>
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}
