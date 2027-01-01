// What the server's reason codes read as, on the results page and the run page.

export const EXITS: Record<string, string> = {
  stop: 'Stop loss',
  trailing_stop: 'Trailing stop',
  target: 'Target',
  part: 'Partial exit',
  opposite: 'Opposite signal',
  time_limit: 'Time limit',
  square_off: 'Closed at the end of the day',
  day_limit: 'Daily limit',
  test_end: 'Still open when the test ended',
  by_hand: 'Closed by you',
  elsewhere: 'Closed outside this strategy',
  review: 'Morning review',
  kept: 'Sold to keep for swing',
  daily_trend: 'Daily Supertrend turned down',
}

export const DAY_ENDS: Record<string, string> = {
  loss: 'Loss for the day',
  profit: 'Profit for the day',
  lock: 'Locked profit',
  stops: 'Stop losses hit',
  losses_in_row: 'Losing trades in a row',
  trades: 'Trades in the day',
  week: 'Loss for the week',
  month: 'Loss for the month',
  total: 'Loss for all strategies',
}

/** Why a signal was not traded. */
export const MISSED: Record<string, string> = {
  ...DAY_ENDS,
  open: 'Too many trades open',
  same_side: 'Too many trades open on the same side',
  per_stock: 'Already traded as often as you allow that day',
  wait: 'Waiting after a stop loss',
  paused: 'Paused after losing trades',
  section_open: 'Most open trades reached',
  no_stop: 'Stop loss could not be placed',
  too_small: 'Money or risk too small for one share or lot',
  too_little: 'Trade smaller than the smallest you set',
  charges: 'Charges too large for what it could make',
  near_limit: 'Too close to its price limit for the day',
  limit_unknown: 'Its price limit for the day was not known',
  no_option: 'No option fits what your strategy allows',
  no_option_prices: 'Its option had no right prices',
  lots_cost_more: 'The lots cost more than the money left',
  moved_too_far: 'Stock had moved too far',
  against_nifty: 'NIFTY was against it',
  low_score: 'Score below the lowest you take',
  ran_away: 'Price had already run past the signal',
  not_filled: 'Limit order not filled in time',
  no_money_to_add: 'No money left to buy more',
}
