import type { ReactNode } from 'react'
import { signTone } from '@/components/books-a/bookStyles'
import { rupees } from '@/components/trade-desk/format'
import { INSET, RULE_LINE } from '@/lib/classes'
import { cn } from '@/lib/utils'
import { MonthCalendar } from './MonthCalendar'

export interface DayResult {
  date: string
  trades: number
  wins: number
  net: number
}

const whole = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 })

function saidOf({ trades, wins, net }: DayResult): string {
  if (trades === 0) return 'no trades'
  const made = net < 0 ? `loss of ${rupees.format(-net)}` : `profit of ${rupees.format(net)}`
  return `${made}, ${wins} of ${trades} trades won`
}

/** What each day of a month made, with the chosen day's trades beside it. */
export function ResultCalendar({
  label,
  results,
  month,
  first,
  last,
  selected,
  onMonth,
  onSelect,
  children,
}: {
  label: string
  results: DayResult[]
  month: string
  first?: string
  last: string
  selected: string | null
  onMonth: (month: string) => void
  onSelect: (date: string) => void
  children: ReactNode
}) {
  const days = new Map(
    results.map((day) => [
      day.date,
      {
        note:
          day.trades === 0 ? (
            '-'
          ) : (
            <span className={signTone(day.net)}>{whole.format(day.net)}</span>
          ),
        said: saidOf(day),
      },
    ])
  )
  return (
    <div className="grid xl:grid-cols-[27rem_minmax(0,1fr)]">
      <div className={cn('border-b py-3 xl:border-r xl:border-b-0', RULE_LINE, INSET)}>
        <MonthCalendar
          label={label}
          month={month}
          days={days}
          selected={selected}
          first={first}
          last={last}
          roomy
          onMonth={onMonth}
          onSelect={onSelect}
        />
      </div>
      <div className="min-w-0">{children}</div>
    </div>
  )
}
