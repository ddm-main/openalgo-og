import { ChevronRight } from 'lucide-react'
import { type ReactNode, useState } from 'react'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { Button } from '@/components/ui/button'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { INSET, RULE_LINE } from '@/lib/classes'
import { cn } from '@/lib/utils'
import { type Problem, useProblemAt, useProblemWithin } from './problems'

/** Marks the setting inside it when something is wrong there, and says what to do. */
export function Marked({
  field,
  className,
  children,
}: {
  field: string
  className?: string
  children: ReactNode
}) {
  const words = useProblemAt(field)
  return (
    <span
      data-field={field}
      className={cn(
        className,
        words && 'bg-loss-soft outline-loss rounded-sm outline-1 outline-offset-4'
      )}
    >
      {children}
      {words ? (
        <span role="alert" className="text-loss text-sm font-medium">
          {words}
        </span>
      ) : null}
    </span>
  )
}

/** At the foot of a form: what has to be corrected, and a button that goes to it. */
export function ProblemLine({
  problems,
  onShow,
}: {
  problems: Problem[]
  onShow: (field: string) => void
}) {
  if (problems.length === 0) return null
  const [{ field, name, words }] = problems
  const rest = problems.length - 1
  return (
    <div className="flex w-full flex-wrap items-center gap-x-3 gap-y-1">
      <p className="text-loss min-w-0 flex-1 basis-64 text-sm">
        {name ? `${name}: ${words}` : words}
        {rest > 0 ? ` ${rest} more after this.` : null}
      </p>
      {field ? (
        <Button variant="outline" className={BAND_BUTTON} onClick={() => onShow(field)}>
          Show it
        </Button>
      ) : null}
    </div>
  )
}

/** Settings most traders leave alone, behind one line. It opens itself for a problem inside. */
export function More({
  title,
  note,
  places,
  children,
}: {
  title: string
  note?: string
  /** Where its settings are, such as `limits.week`. */
  places: string[]
  children: ReactNode
}) {
  const [opened, setOpened] = useState(false)
  const open = useProblemWithin(places) || opened
  return (
    <Collapsible open={open} onOpenChange={setOpened}>
      <CollapsibleTrigger
        className={cn(
          'hover:bg-raised flex min-h-11 w-full items-center gap-2 border-t text-left text-sm font-medium',
          RULE_LINE,
          INSET
        )}
      >
        <ChevronRight aria-hidden className={cn('size-4 shrink-0', open && 'rotate-90')} />
        {title}
        {note ? <span className="text-text-2 font-normal"> {note}</span> : null}
      </CollapsibleTrigger>
      <CollapsibleContent className={cn('border-t', RULE_LINE)}>{children}</CollapsibleContent>
    </Collapsible>
  )
}
