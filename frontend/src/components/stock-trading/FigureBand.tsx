import type { ReactNode } from 'react'
import { signTone } from '@/components/books-a/bookStyles'
import { rupees } from '@/components/trade-desk/format'
import { INSET, MICRO, MISSING, RULE_LINE } from '@/lib/classes'
import { cn } from '@/lib/utils'

export interface BandFigure {
  label: string
  value: ReactNode
  /** A smaller line under it. */
  note?: ReactNode
}

/** Money made or lost in its colour, or the missing mark. */
export function Money({ value }: { value: number | null | undefined }) {
  if (value === null || value === undefined) return MISSING
  return <span className={signTone(value)}>{rupees.format(value)}</span>
}

/** How many of the trades won, such as 4 of 9 (44%). */
export function Won({ wins, trades }: { wins: number; trades: number }) {
  return trades === 0 ? MISSING : `${wins} of ${trades} (${Math.round((wins / trades) * 100)}%)`
}

/** A page's main figures side by side. */
export function FigureBand({ label, figures }: { label: string; figures: BandFigure[] }) {
  return (
    <section aria-label={label} className={cn('bg-surface border-b py-3', RULE_LINE, INSET)}>
      <dl className="flex flex-wrap gap-x-10 gap-y-3">
        {figures.map((figure) => (
          <div key={figure.label} className="flex flex-col gap-0.5">
            <dt className={MICRO}>{figure.label}</dt>
            <dd className="font-mono text-lg leading-6 font-medium">{figure.value}</dd>
            {figure.note ? <dd className="text-text-2 text-xs">{figure.note}</dd> : null}
          </div>
        ))}
      </dl>
    </section>
  )
}
