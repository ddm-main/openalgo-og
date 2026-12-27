import { ChevronRight, ExternalLink, PanelLeftClose, PanelLeftOpen } from 'lucide-react'
import { useId } from 'react'
import { Link, useLocation } from 'react-router'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { isOffsite, type NavGroup, type NavItem, navSection } from '@/config/navigation'
import { useNavGroups } from '@/hooks/useNavGroups'
import { RULE } from '@/lib/classes'
import { tools } from '@/lib/tools'
import { cn } from '@/lib/utils'
import { useNavSectionStore } from '@/stores/navSectionStore'
import { BrandMark } from './BrandMark'
import { NavEntryLink } from './NavEntryLink'
import { TOOL_HREFS } from './navPlace'

// Rows are 36 on tablets, where the rail is tapped, and 28 from 1280.
const ROW =
  'flex h-9 items-center gap-2 rounded-md text-sm transition-colors duration-120 ease-out outline-ring focus-visible:outline-2 focus-visible:-outline-offset-2 motion-reduce:transition-none xl:h-7'
// On the canvas ground a hovered control takes the surface, one step up.
const IDLE = 'text-text-2 hover:bg-surface hover:text-foreground'

const ACCENT = <span aria-hidden="true" className="absolute inset-y-0 left-0 w-0.5 bg-brand" />

interface RailItemProps {
  item: NavItem
  pathname: string
  expanded: boolean
  current: boolean
  /** A page inside an open section: its name lines up under the section's. */
  nested?: boolean
  onClick?: () => void
}

function RailItem({ item, pathname, expanded, current, nested = false, onClick }: RailItemProps) {
  const link = (
    <NavEntryLink
      item={item}
      pathname={pathname}
      onClick={onClick}
      aria-label={expanded ? undefined : item.label}
      className={cn(
        ROW,
        expanded ? 'px-2' : 'justify-center',
        nested && 'pl-8',
        current ? 'bg-pressed font-medium text-foreground' : IDLE
      )}
    >
      {!nested && <item.icon aria-hidden="true" className="size-4 shrink-0" />}
      {expanded && <span className="min-w-0 flex-1 truncate">{item.label}</span>}
      {expanded && item.href === '/tools' && (
        <span aria-hidden="true" className="font-mono text-xs text-text-3">
          {tools.length}
        </span>
      )}
      {expanded && isOffsite(item) && (
        <ExternalLink aria-hidden="true" className="size-4 shrink-0 text-text-3" />
      )}
    </NavEntryLink>
  )

  return (
    <li className="relative px-2">
      {current && ACCENT}
      {expanded ? (
        link
      ) : (
        <Tooltip>
          <TooltipTrigger asChild>{link}</TooltipTrigger>
          <TooltipContent side="right">{item.label}</TooltipContent>
        </Tooltip>
      )}
    </li>
  )
}

interface RailSectionProps {
  group: NavGroup
  pathname: string
  /** The entry the page belongs to, wherever it is in the menu. */
  currentHref: string | undefined
}

/** A main section in the open rail: its name, and its pages once it is clicked. */
function RailSection({ group, pathname, currentHref }: RailSectionProps) {
  const open = useNavSectionStore((state) => state.openSection === group.label)
  const toggleSection = useNavSectionStore((state) => state.toggleSection)
  const listId = useId()
  const holdsPage = group.items.some((item) => item.href === currentHref)

  return (
    <li>
      <div className="relative px-2">
        {/* Closed, the section stands in for the page it holds. */}
        {holdsPage && !open && ACCENT}
        <button
          type="button"
          aria-expanded={open}
          aria-controls={open ? listId : undefined}
          onClick={() => toggleSection(group.label)}
          className={cn(
            ROW,
            'w-full px-2 text-left',
            holdsPage ? 'font-medium text-foreground hover:bg-surface' : IDLE,
            holdsPage && !open && 'bg-pressed'
          )}
        >
          <group.icon aria-hidden="true" className="size-4 shrink-0" />
          <span className="min-w-0 flex-1 truncate">{group.label}</span>
          <ChevronRight
            aria-hidden="true"
            className={cn('size-4 shrink-0 text-text-3', open && 'rotate-90')}
          />
        </button>
      </div>
      {open && (
        <ul id={listId} aria-label={group.label} className="pb-1">
          {group.items.map((item) => (
            <RailItem
              key={item.href}
              item={item}
              pathname={pathname}
              expanded
              nested
              current={currentHref === item.href}
            />
          ))}
        </ul>
      )}
    </li>
  )
}

/** A main section in the folded rail: one icon, whose pages open in a menu beside it. */
function FoldedSection({ group, pathname, currentHref }: RailSectionProps) {
  const holdsPage = group.items.some((item) => item.href === currentHref)

  return (
    <li className="relative px-2">
      {holdsPage && ACCENT}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <button
            type="button"
            aria-label={group.label}
            title={group.label}
            className={cn(
              ROW,
              'w-full justify-center',
              holdsPage ? 'bg-pressed text-foreground' : IDLE
            )}
          >
            <group.icon aria-hidden="true" className="size-4 shrink-0" />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent side="right" align="start">
          <DropdownMenuLabel>{group.label}</DropdownMenuLabel>
          {group.items.map((item) => (
            <DropdownMenuItem key={item.href} asChild>
              <NavEntryLink
                item={item}
                pathname={pathname}
                className={cn(currentHref === item.href && 'bg-pressed font-medium')}
              >
                <item.icon aria-hidden="true" className="size-4 shrink-0" />
                {item.label}
              </NavEntryLink>
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
    </li>
  )
}

interface SideRailProps {
  /** 192 with names, or 56 with one icon for each main section. */
  expanded: boolean
  onToggle: () => void
  className?: string
}

/**
 * The default navigation from 768 up: every destination of the navbar and the
 * profile menu, under its main sections. Only the sections are listed until one
 * is clicked, and one is open at a time. The page a sub-page belongs to, or the
 * closed section that holds it, is drawn as the current place (pressed ground,
 * accent rule at the left edge).
 */
export function SideRail({ expanded, onToggle, className }: SideRailProps) {
  const { pathname } = useLocation()
  const groups = useNavGroups()
  const closeSections = useNavSectionStore((state) => state.closeSections)
  const section = navSection(
    pathname,
    groups.flatMap((group) => group.items),
    TOOL_HREFS
  )
  const toggleLabel = expanded ? 'Collapse navigation' : 'Expand navigation'

  const toggle = (
    <button
      type="button"
      onClick={onToggle}
      aria-label={toggleLabel}
      className={cn(ROW, IDLE, 'w-full', expanded ? 'px-2' : 'justify-center')}
    >
      {expanded ? (
        <PanelLeftClose aria-hidden="true" className="size-4 shrink-0" />
      ) : (
        <PanelLeftOpen aria-hidden="true" className="size-4 shrink-0" />
      )}
      {expanded && <span>Collapse</span>}
    </button>
  )

  return (
    <nav
      aria-label="Main"
      data-state={expanded ? 'expanded' : 'collapsed'}
      className={cn(
        'flex shrink-0 flex-col border-r border-line bg-canvas',
        RULE,
        expanded ? 'w-48' : 'w-14',
        className
      )}
    >
      <div
        className={cn(
          'flex h-12 shrink-0 items-center border-b border-line',
          RULE,
          expanded ? 'px-4' : 'justify-center'
        )}
      >
        <Link
          to="/dashboard"
          className="flex items-center gap-3 rounded-md outline-ring outline-offset-2 focus-visible:outline-2"
        >
          <BrandMark wordmark={expanded} />
        </Link>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain py-1 [scrollbar-width:thin]">
        <ul>
          {groups.map((group) => {
            const [only, ...others] = group.items
            if (others.length === 0) {
              return (
                <RailItem
                  key={group.label}
                  item={only}
                  pathname={pathname}
                  expanded={expanded}
                  current={section?.href === only.href}
                  onClick={closeSections}
                />
              )
            }
            const Section = expanded ? RailSection : FoldedSection
            return (
              <Section
                key={group.label}
                group={group}
                pathname={pathname}
                currentHref={section?.href}
              />
            )
          })}
        </ul>
      </div>

      <div className={cn('flex h-10 shrink-0 items-center border-t border-line px-2', RULE)}>
        {expanded ? (
          toggle
        ) : (
          <Tooltip>
            <TooltipTrigger asChild>{toggle}</TooltipTrigger>
            <TooltipContent side="right">{toggleLabel}</TooltipContent>
          </Tooltip>
        )}
      </div>
    </nav>
  )
}
