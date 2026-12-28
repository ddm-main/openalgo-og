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
    /** What the list is, for a day that has none yet. */
    about: string
    /** Said once the daily list is turned on. */
    dailyOn: string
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
    daily:
      'Makes the list by itself at the scan time, then updates it: new stocks are added, and those that no longer pass are removed for the day unless you have traded them. Keep this computer on with its lid open, and log in to your broker first.',
    trial: ' A live scan uses the prices of its own time.',
    make: 'Scan now',
    makeFailed: 'The scan could not start. Try again.',
    about: 'Stocks moving on high volume today, found with your filters and live prices.',
    dailyOn: 'The scan now runs every trading day.',
    noList: 'No scan ran on this day',
    howFound:
      'OpenAlgo can work out which stocks your filters would have listed, from the real prices of that day.',
    missed: 'had no price',
  },
  swing: {
    title: 'Swing stocks',
    page: 'Swing Stocks',
    configure: 'Configure swing stocks',
    daily:
      'Makes the list by itself at 8:00 am, or as soon as OpenAlgo is running after that, from the last closing prices.',
    trial: '',
    make: 'Make the list now',
    makeFailed: 'The list could not be started. Try again.',
    about:
      'Stocks in a steady rise, to buy and keep for some days. A swing strategy trades them when its Stocks setting is "The day\'s list from my swing filters".',
    dailyOn: 'The list is now made every trading day.',
    noList: 'No list was made for this day',
    howFound:
      'OpenAlgo can work out which stocks your filters would have listed that morning, from the closing prices of the day before.',
    missed: 'cannot be traded at your broker',
  },
}
