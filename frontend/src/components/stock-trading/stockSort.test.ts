import { describe, expect, it } from 'vitest'
import type { DayStock } from '@/api/stock-trading'
import { type SORTS, sortStocks, startOf } from './stockSort'

const stock = (symbol: string, changes: Partial<DayStock>): DayStock => ({
  id: 1,
  symbol,
  name: symbol,
  side: 'buy',
  price: 100,
  change_pct: 5,
  volume: 100,
  compared_volume: 50,
  volume_rule: 'full_day',
  market_cap: 100,
  joined_at: '2026-12-28T09:30:05+05:30',
  removed: false,
  day_close: null,
  ...changes,
})

const stocks = [
  stock('B', { side: 'sell', price: 300, change_pct: -6, volume: 900, compared_volume: 900 }),
  stock('C', {
    price: 20,
    change_pct: 7,
    market_cap: null,
    joined_at: '2026-12-28T10:15:05+05:30',
  }),
  stock('A', { price: 100, change_pct: 5, volume: 500, compared_volume: 100, market_cap: 900 }),
]
const order = (key: (typeof SORTS)[number]['key'], turned = false) => {
  const sort = startOf(key)
  return sortStocks(stocks, turned ? { key, down: !sort.down } : sort)
    .map(({ symbol }) => symbol)
    .join('')
}

describe('sortStocks', () => {
  it('starts names and times from the first, and numbers from the largest', () => {
    expect(order('name')).toBe('ABC')
    expect(order('side')).toBe('CAB')
    expect(order('price')).toBe('BAC')
    expect(order('change')).toBe('CAB')
    // Five times its average comes before more shares at one time theirs.
    expect(order('volume')).toBe('ACB')
    expect(order('joined_at')).toBe('BAC')
  })

  it('turns round, and keeps a stock without the figure last either way', () => {
    expect(order('price', true)).toBe('CAB')
    expect(order('market_cap')).toBe('ABC')
    expect(order('market_cap', true)).toBe('BAC')
  })

  it('leaves the list as it came without a choice, and never changes it', () => {
    expect(sortStocks(stocks, null)).toBe(stocks)
    order('name')
    expect(stocks.map(({ symbol }) => symbol)).toEqual(['B', 'C', 'A'])
  })
})
