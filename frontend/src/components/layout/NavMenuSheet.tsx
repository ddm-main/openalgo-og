import { ChevronRight, Menu } from 'lucide-react'
import { useId } from 'react'
import { Link, useLocation } from 'react-router'
import { Button } from '@/components/ui/button'
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from '@/components/ui/sheet'
import { type NavGroup, navSection } from '@/config/navigation'
import { useNavGroups } from '@/hooks/useNavGroups'
import { RULE } from '@/lib/classes'
import { cn } from '@/lib/utils'
import { useNavSectionStore } from '@/stores/navSectionStore'
import { AccountModeActions } from './AccountControls'
import { BrandMark } from './BrandMark'
import { NavEntryLink } from './NavEntryLink'
import { TOOL_HREFS } from './navPlace'

const ROW =
  'flex min-h-[44px] w-full items-center gap-3 rounded-md px-3 text-left text-sm transition-colors duration-120 ease-out outline-ring touch-manipulation focus-visible:outline-2 focus-visible:-outline-offset-2 motion-reduce:transition-none'
const IDLE = 'text-text-2 hover:bg-raised hover:text-foreground active:bg-pressed'
const CURRENT = 'bg-pressed font-medium text-foreground'
const ACCENT = <span aria-hidden="true" className="absolute inset-y-0 left-0 z-10 w-0.5 bg-brand" />

interface SheetSectionProps {
  group: NavGroup
  pathname: string
  /** The entry the page belongs to, wherever it is in the menu. */
  currentHref: string | undefined
  onNavigate: () => void
}

/** A main section of the phone menu. A section of one page is that page's link. */
function SheetSection({ group, pathname, currentHref, onNavigate }: SheetSectionProps) {
  const open = useNavSectionStore((state) => state.openSection === group.label)
  const toggleSection = useNavSectionStore((state) => state.toggleSection)
  const listId = useId()
  const single = group.items.length === 1
  const holdsPage = group.items.some((item) => item.href === currentHref)

  const pages = group.items.map((item) => {
    const current = currentHref === item.href
    return (
      <li key={item.href} className="relative min-w-0">
        {current && ACCENT}
        <NavEntryLink
          item={item}
          pathname={pathname}
          onClick={onNavigate}
          className={cn(ROW, current ? CURRENT : IDLE)}
        >
          <item.icon aria-hidden="true" className="size-5 shrink-0" />
          <span className="min-w-0 truncate">{item.label}</span>
        </NavEntryLink>
      </li>
    )
  })
  if (single) return <ul>{pages}</ul>

  return (
    <div>
      <div className="relative">
        {/* Closed, the section stands in for the page it holds. */}
        {holdsPage && !open && ACCENT}
        <button
          type="button"
          aria-expanded={open}
          aria-controls={open ? listId : undefined}
          onClick={() => toggleSection(group.label)}
          className={cn(ROW, holdsPage && !open ? CURRENT : IDLE)}
        >
          <group.icon aria-hidden="true" className="size-5 shrink-0" />
          <span className="min-w-0 flex-1 truncate">{group.label}</span>
          <ChevronRight
            aria-hidden="true"
            className={cn('size-5 shrink-0 text-text-3', open && 'rotate-90')}
          />
        </button>
      </div>
      {open && (
        <ul id={listId} aria-label={group.label} className="grid grid-cols-2 gap-1 pb-2">
          {pages}
        </ul>
      )}
    </div>
  )
}

interface NavMenuSheetProps {
  open: boolean
  onOpenChange: (open: boolean) => void
}

/**
 * The phone menu: the app bar's menu button and the full-height sheet it
 * opens, holding the rail's main sections, each opened by a tap, plus the mode and
 * theme switches the phone bar has no room for. The bottom bar's Menu button
 * opens the same sheet, which is why its state belongs to the caller.
 */
export function NavMenuSheet({ open, onOpenChange }: NavMenuSheetProps) {
  const { pathname } = useLocation()
  const groups = useNavGroups()
  const section = navSection(
    pathname,
    groups.flatMap((group) => group.items),
    TOOL_HREFS
  )
  const close = () => onOpenChange(false)

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetTrigger asChild>
        <Button variant="ghost" size="icon-touch" className="shrink-0 md:hidden">
          <Menu aria-hidden="true" />
          <span className="sr-only">Toggle menu</span>
        </Button>
      </SheetTrigger>
      <SheetContent
        side="left"
        className="w-full gap-0 overflow-y-auto overscroll-contain bg-surface p-0 sm:max-w-sm"
        onOpenAutoFocus={(event) => {
          // Radix starts on the first control that is not a link, which here is
          // the Live and Analyze switch: an Enter or Space pressed as the sheet
          // opens would switch the server's mode. Start on Close instead.
          const sheet = event.currentTarget
          const closeButton =
            sheet instanceof HTMLElement
              ? sheet.querySelector<HTMLElement>('[data-slot="sheet-close"]')
              : null
          if (!closeButton) return
          event.preventDefault()
          closeButton.focus()
        }}
      >
        {/* Visually hidden but accessible for screen readers */}
        <SheetHeader className="sr-only">
          <SheetTitle>Navigation Menu</SheetTitle>
          <SheetDescription>Main navigation and quick access links</SheetDescription>
        </SheetHeader>

        <div className={cn('flex h-14 shrink-0 items-center border-b border-line px-4', RULE)}>
          <Link
            to="/dashboard"
            onClick={close}
            className="flex items-center gap-3 rounded-md outline-ring outline-offset-2 focus-visible:outline-2"
          >
            <BrandMark />
          </Link>
        </div>

        <AccountModeActions className={cn('border-b border-line p-1', RULE)} />

        <nav aria-label="All pages" className="px-1 pt-1 pb-3">
          {groups.map((group) => (
            <SheetSection
              key={group.label}
              group={group}
              pathname={pathname}
              currentHref={section?.href}
              onNavigate={close}
            />
          ))}
        </nav>
      </SheetContent>
    </Sheet>
  )
}
