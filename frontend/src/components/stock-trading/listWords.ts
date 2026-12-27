import type { ListKind } from '@/api/stock-trading'

/** What each list's page says: the intraday list is scanned live, the swing one made from closes. */
export const LIST_WORDS: Record<
  ListKind,
  {
    title: string
    /** The page's name in the menu. */
    page: string
    configure: string
    daily: string
    /** Added after how many stocks a try found. */
    trial: string
    make: string
    makeFailed: string
    /** Why there is no list today, while the daily list is off. */
    off: string
    noList: string
    howFound: string
    /** What a stock on the list without a price means. */
    missed: string
  }
> = {
  stock: {
    title: 'Intraday stocks',
    page: 'Intraday Stocks',
    configure: 'Configure intraday stocks',
    daily: 'Makes the list by itself at the scan time, then keeps adding stocks.',
    trial: ' A live scan uses the prices of its own time.',
    make: 'Scan now',
    makeFailed: 'The scan could not start. Try again.',
    off: 'The daily scan is off. Turn it on in Configure, or press Scan now.',
    noList: 'No scan ran on this day',
    howFound:
      'OpenAlgo can work out which stocks your filters would have listed, from the real prices of that day.',
    missed: 'had no price',
  },
  swing: {
    title: 'Swing stocks',
    page: 'Swing Stocks',
    configure: 'Configure swing stocks',
    daily: 'Makes the list by itself at 8:00 am, from the last closing prices.',
    trial: '',
    make: 'Make the list now',
    makeFailed: 'The list could not be started. Try again.',
    off: 'The daily list is off. Turn it on in Configure, or press Make the list now.',
    noList: 'No list was made for this day',
    howFound:
      'OpenAlgo can work out which stocks your filters would have listed that morning, from the closing prices of the day before.',
    missed: 'cannot be traded at your broker',
  },
}
