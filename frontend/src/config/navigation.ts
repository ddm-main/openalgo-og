import {
  BarChart3,
  Bell,
  BellRing,
  BookOpen,
  Bot,
  Boxes,
  CalendarDays,
  CandlestickChart,
  ChartNoAxesCombined,
  CirclePlay,
  ClipboardList,
  Code2,
  Database,
  FileBarChart,
  FileStack,
  FileText,
  FlaskConical,
  Hammer,
  HardDrive,
  History,
  Key,
  Layers,
  LayoutDashboard,
  ListFilter,
  type LucideIcon,
  MonitorCog,
  MonitorSmartphone,
  Repeat,
  Rewind,
  Search,
  Settings,
  Sigma,
  SlidersHorizontal,
  SquareTerminal,
  Table2,
  TrendingUp,
  User,
  Workflow,
  Wrench,
  Zap,
} from 'lucide-react'

export interface NavItem {
  href: string
  label: string
  icon: LucideIcon
  /** Served by Flask (not a React route): render as a full-page link. */
  external?: boolean
  /**
   * Desktop navbar only: below this Tailwind breakpoint the item leaves the
   * bar and is listed under More instead. Items without it always stay.
   */
  collapseBelow?: 'lg' | 'xl'
}

// Main navigation items shown in desktop navbar
export const navItems: NavItem[] = [
  { href: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { href: '/orderbook', label: 'Orderbook', icon: ClipboardList },
  { href: '/tradebook', label: 'Tradebook', icon: FileText, collapseBelow: 'lg' },
  { href: '/positions', label: 'Positions', icon: TrendingUp },
  { href: '/trading', label: 'Trading', icon: CandlestickChart, collapseBelow: 'lg' },
  { href: '/agent', label: 'Agent', icon: Bot, collapseBelow: 'lg' },
  { href: '/platforms', label: 'Platforms', icon: Layers, collapseBelow: 'xl' },
  { href: '/strategy', label: 'Strategies', icon: Boxes, collapseBelow: 'xl' },
  { href: '/logs', label: 'Logs', icon: FileBarChart, collapseBelow: 'xl' },
  { href: '/tools', label: 'Tools', icon: Wrench, collapseBelow: 'xl' },
]

// Items shown in mobile bottom navigation, before its Menu button. Tradebook
// is reached from Menu, so Trading fits in the bar.
export const bottomNavItems: NavItem[] = [
  { href: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { href: '/orderbook', label: 'Orderbook', icon: ClipboardList },
  { href: '/positions', label: 'Positions', icon: TrendingUp },
  { href: '/trading', label: 'Trading', icon: CandlestickChart },
]

// Profile dropdown menu items
export const profileMenuItems: NavItem[] = [
  { href: '/profile', label: 'Profile', icon: User },
  { href: '/apikey', label: 'API Key', icon: Key },
  // Action Center stays immediately after API Key. It was moved here out of the
  // main navbar on that understanding and a test pins the adjacency, so a new
  // entry goes after it rather than between the two.
  { href: '/action-center', label: 'Action Center', icon: Bell },
  // Phones and TVs signed in with a code; opens before a broker login.
  { href: '/devices', label: 'Connected devices', icon: MonitorSmartphone },
  { href: '/master-contract', label: 'Master Contract', icon: FileStack },
  // One entry for every alert channel. /alerts links to the Telegram,
  // WhatsApp, Slack and Discord pages, so none needs an entry of its own.
  { href: '/alerts', label: 'Alerts', icon: BellRing },
  { href: '/holdings', label: 'Holdings', icon: ClipboardList },
  { href: '/flow', label: 'Flow Editor', icon: Workflow },
  { href: '/scalping', label: 'Scalping', icon: Zap },
  { href: '/python', label: 'Python Strategies', icon: Code2 },
  { href: '/pnl-tracker', label: 'PnL Tracker', icon: BarChart3 },
  { href: '/historify', label: 'Historify', icon: Database },
  { href: '/search/token', label: 'Search', icon: Search },
  { href: '/sandbox', label: 'Sandbox', icon: FlaskConical },
  { href: '/admin', label: 'Admin', icon: Settings },
]

// Pages listed in the side rail and the phone menu only.
export const sectionItems: NavItem[] = [
  { href: '/stock-trading', label: 'Intraday Stocks', icon: ListFilter },
  { href: '/stock-trading/swing', label: 'Swing Stocks', icon: ListFilter },
  { href: '/stock-trading/setups', label: 'Stock Strategies', icon: SlidersHorizontal },
  { href: '/stock-trading/past-tests', label: 'Past Tests', icon: History },
  { href: '/stock-trading/replay', label: 'Day Replay', icon: Rewind },
  { href: '/stock-trading/run', label: 'Run Stock Strategies', icon: CirclePlay },
  { href: '/option-trading', label: 'Option Days', icon: CalendarDays },
  { href: '/option-trading/setups', label: 'Option Strategies', icon: SlidersHorizontal },
  { href: '/option-trading/past-tests', label: 'Option Past Tests', icon: History },
  { href: '/option-trading/replay', label: 'Option Day Replay', icon: Rewind },
  { href: '/option-trading/run', label: 'Run Option Strategies', icon: CirclePlay },
  { href: '/optionchain', label: 'Option Chain', icon: Table2 },
  { href: '/strategybuilder', label: 'Strategy Builder', icon: Hammer },
]

// Shared utility to check if a route is active.
// Every nav item is a leaf route, so an exact match is all that is needed.
export function isActiveRoute(pathname: string, href: string): boolean {
  return pathname === href
}

export interface NavGroup {
  label: string
  /** Drawn beside the section's name, and alone when the rail is folded. */
  icon: LucideIcon
  items: NavItem[]
}

// Looked up rather than restated, so a group can never carry a label, icon or
// path that differs from the menus above.
function entry(href: string): NavItem {
  const item = [...navItems, ...profileMenuItems, ...sectionItems].find(
    (candidate) => candidate.href === href
  )
  if (!item) throw new Error(`No navigation entry for ${href}`)
  return item
}

/**
 * Every destination of the navbar and the profile menu, and the pages listed
 * only here, regrouped for the side rail and the phone menu. A section of one
 * page is drawn as that page; the others open on a click.
 */
export const navGroups: NavGroup[] = [
  { label: 'Home', icon: LayoutDashboard, items: [entry('/dashboard')] },
  {
    label: 'Books',
    icon: BookOpen,
    items: [
      entry('/positions'),
      entry('/orderbook'),
      entry('/tradebook'),
      entry('/holdings'),
      entry('/pnl-tracker'),
      entry('/action-center'),
    ],
  },
  {
    label: 'Terminals',
    icon: SquareTerminal,
    items: [entry('/trading'), entry('/agent')],
  },
  {
    label: 'Stock Trading',
    icon: ChartNoAxesCombined,
    items: [
      entry('/stock-trading'),
      entry('/stock-trading/swing'),
      entry('/stock-trading/setups'),
      entry('/stock-trading/past-tests'),
      entry('/stock-trading/replay'),
      entry('/stock-trading/run'),
    ],
  },
  {
    label: 'Option Trading',
    icon: Sigma,
    items: [
      entry('/option-trading'),
      entry('/option-trading/setups'),
      entry('/option-trading/past-tests'),
      entry('/option-trading/replay'),
      entry('/option-trading/run'),
      entry('/scalping'),
      entry('/strategy'),
      entry('/optionchain'),
      entry('/strategybuilder'),
    ],
  },
  { label: 'Tools', icon: Wrench, items: [entry('/tools')] },
  {
    label: 'Automate',
    icon: Repeat,
    items: [entry('/python'), entry('/flow'), entry('/platforms'), entry('/alerts')],
  },
  {
    label: 'Data',
    icon: HardDrive,
    items: [entry('/historify'), entry('/search/token'), entry('/master-contract')],
  },
  {
    label: 'System',
    icon: MonitorCog,
    items: [
      entry('/logs'),
      entry('/sandbox'),
      entry('/apikey'),
      entry('/devices'),
      entry('/admin'),
      entry('/profile'),
    ],
  },
]

/** A link that leaves OpenAlgo for another site, opened in a new tab. */
export function isOffsite(item: NavItem): boolean {
  return /^https?:\/\//.test(item.href)
}

/**
 * The entry a page belongs to, for drawing it as the current place: its own
 * entry, else the one whose path is the longest prefix of the page's (Live
 * Logs under Logs), else Tools for a page the Tools hub lists. Only an exact
 * match is the current page for assistive technology (`isActiveRoute`); this
 * is the look alone.
 */
export function navSection(
  pathname: string,
  items: NavItem[],
  toolHrefs: readonly string[] = []
): NavItem | undefined {
  let best: NavItem | undefined
  for (const item of items) {
    if (isOffsite(item)) continue
    const inside = pathname === item.href || pathname.startsWith(`${item.href}/`)
    if (inside && (!best || item.href.length > best.href.length)) best = item
  }
  if (best) return best
  const inTools = toolHrefs.some((href) => pathname === href || pathname.startsWith(`${href}/`))
  return inTools ? items.find((item) => item.href === '/tools') : undefined
}
