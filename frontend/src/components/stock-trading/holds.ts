import type { Hold, ListKind } from '@/api/stock-trading'

/** What a stock can be traded for, as the page says it. */
export const HOLD_WORDS: Record<Hold, string> = {
  day: 'Same day',
  swing: 'Swing',
  both: 'Same day or swing',
}

/** The kinds of strategy that trade such a stock. */
export const KINDS_OF: Record<Hold, ListKind[]> = {
  day: ['stock'],
  swing: ['swing'],
  both: ['stock', 'swing'],
}

/** Both kinds of stock strategy, in the order every query asks for them. */
export const STOCK_KINDS: ListKind[] = ['stock', 'swing']
