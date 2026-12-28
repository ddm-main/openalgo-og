import type { DayStock, ListedStock } from '@/api/stock-trading'

type SortKey =
  | 'name'
  | 'side'
  | 'price'
  | 'trend'
  | 'change'
  | 'week'
  | 'volume'
  | 'market_cap'
  | 'joined_at'

export interface StockSort {
  key: SortKey
  down: boolean
}

/** What each choice orders by. Volume is ordered as it is shown: times its average. */
const VALUES: Record<SortKey, (stock: ListedStock) => string | number | null> = {
  name: (stock) => stock.symbol,
  side: (stock) => stock.side,
  price: (stock) => stock.price,
  trend: (stock) => stock.trend_pct ?? null,
  change: (stock) => stock.change_pct,
  week: (stock) => stock.week_pct ?? null,
  volume: (stock) => (stock.compared_volume ? stock.volume / stock.compared_volume : stock.volume),
  market_cap: (stock) => stock.market_cap,
  joined_at: (stock) => (stock as Partial<DayStock>).joined_at ?? null,
}

export const SORTS: { key: SortKey; label: string }[] = [
  { key: 'name', label: 'Name' },
  { key: 'side', label: 'Buy or sell' },
  { key: 'price', label: 'Price' },
  { key: 'trend', label: 'Trend' },
  { key: 'change', label: 'Day change' },
  { key: 'week', label: '7-day change' },
  { key: 'volume', label: 'Volume' },
  { key: 'market_cap', label: 'Market cap' },
  { key: 'joined_at', label: 'Listed at' },
]

/** Names, sides and times start from the first; numbers from the largest. */
export const startOf = (key: SortKey): StockSort => ({
  key,
  down: !['name', 'side', 'joined_at'].includes(key),
})

/** The stocks in the chosen order, one without the value last either way. */
export function sortStocks<T extends ListedStock>(stocks: T[], sort: StockSort | null): T[] {
  if (!sort) return stocks
  const value = VALUES[sort.key]
  return [...stocks].sort((one, other) => {
    const [a, b] = [value(one), value(other)]
    if (a === null || b === null) return Number(a === null) - Number(b === null)
    const order =
      typeof a === 'string' && typeof b === 'string' ? a.localeCompare(b) : Number(a) - Number(b)
    return sort.down ? -order : order
  })
}
