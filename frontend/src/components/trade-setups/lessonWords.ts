import type { TriedChange } from '@/api/trade-setups'

/** What a trade shows, by the server's name for it: a short title, and what it means. */
export const LESSONS: Record<string, { title: string; meaning: string }> = {
  target: { title: 'Reached its target', meaning: 'The entry and the target were right.' },
  won: { title: 'Closed in profit', meaning: 'It closed in profit before the target.' },
  charges: {
    title: 'Charges took the profit',
    meaning: 'The price went the right way, but by less than the charges.',
  },
  came_back: {
    title: 'Stopped, then the price came back',
    meaning: 'The stop loss was hit, and the price then went the right way.',
  },
  gave_back: {
    title: 'Was in profit, then lost',
    meaning: 'It was ahead by at least half of its stop loss distance and gave it back.',
  },
  wrong_start: {
    title: 'Wrong from the start',
    meaning: 'The price never went the right way, so the entry signal was false.',
  },
  drifted: {
    title: 'Moved too little',
    meaning: 'The price went a little the right way and turned before it was worth taking.',
  },
}

const DOUBTS: Record<string, string> = {
  few: 'it had fewer than 30 trades, which prove little',
  loses: 'it still made no money after charges',
  latest_loses: 'it made no money in the latest days',
  lucky: 'its two best trades made all of its profit',
}

/** Whether a tried change is worth using, in a sentence. */
export function verdictOn(change: TriedChange, own: TriedChange): string {
  if (change.all.trades === 0) return 'Do not use it: it never traded.'
  const why = change.doubts.map((doubt) => DOUBTS[doubt] ?? doubt).join(', and ')
  if (change.better) {
    return why ? `Better than now, but ${why}.` : 'Better than now, and it passed every check.'
  }
  if (change.earlier && own.earlier && change.earlier.net > own.earlier.net) {
    return 'Do not use it: it was better in the earlier days only.'
  }
  return 'Do not use it: it was no better than now.'
}
