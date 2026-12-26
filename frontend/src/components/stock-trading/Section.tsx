import { CircleAlert } from 'lucide-react'
import type { ReactNode } from 'react'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Spinner } from '@/components/ui/page-loader'
import { INSET, RULE_LINE } from '@/lib/classes'
import { cn } from '@/lib/utils'

/** A titled band of a Stock Trading page. */
export function Section({
  title,
  detail,
  actions,
  children,
}: {
  title: string
  detail?: string
  actions?: ReactNode
  children?: ReactNode
}) {
  return (
    <section aria-label={title} className={cn('bg-surface border-b', RULE_LINE)}>
      <div
        className={cn(
          'flex flex-wrap items-center gap-x-4 gap-y-2 border-b py-2',
          RULE_LINE,
          INSET
        )}
      >
        <div className="min-w-0 flex-1 basis-64">
          <h2 className="text-sm leading-5 font-semibold">{title}</h2>
          {detail ? <p className="text-text-2 text-sm leading-5">{detail}</p> : null}
        </div>
        {actions}
      </div>
      {children}
    </section>
  )
}

/** What went wrong and what to do, inside a band. */
export function Problem({ children }: { children: ReactNode }) {
  return (
    <div className={cn('py-3', INSET)}>
      <Alert variant="destructive">
        <CircleAlert />
        <AlertDescription>{children}</AlertDescription>
      </Alert>
    </div>
  )
}

export function Loading({ children }: { children: ReactNode }) {
  return (
    <div className="text-text-2 flex items-center justify-center gap-2 py-24 text-sm">
      <Spinner />
      {children}
    </div>
  )
}
