import type { ReactNode } from 'react'
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from '@/components/ui/sheet'
import { INSET, RULE_LINE } from '@/lib/classes'
import { cn } from '@/lib/utils'

/** Settings that stay out of the way: a panel from the right edge, with its buttons at the foot. */
export function SidePanel({
  title,
  detail,
  trigger,
  open,
  onOpenChange,
  footer,
  children,
}: {
  title: string
  detail: string
  /** The button that opens it, when the page does not open it itself. */
  trigger?: ReactNode
  open?: boolean
  onOpenChange?: (open: boolean) => void
  footer?: ReactNode
  children: ReactNode
}) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      {trigger ? <SheetTrigger asChild>{trigger}</SheetTrigger> : null}
      <SheetContent className="w-full gap-0 sm:max-w-3xl">
        <SheetHeader className="pr-14">
          <SheetTitle>{title}</SheetTitle>
          <SheetDescription>{detail}</SheetDescription>
        </SheetHeader>
        <div className={cn('min-h-0 flex-1 overflow-y-auto border-t', RULE_LINE)}>{children}</div>
        {footer ? (
          <div className={cn('flex flex-wrap justify-end gap-2 border-t py-3', RULE_LINE, INSET)}>
            {footer}
          </div>
        ) : null}
      </SheetContent>
    </Sheet>
  )
}
