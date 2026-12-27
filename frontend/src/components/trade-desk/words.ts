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
  elsewhere: 'Closed outside this setup',
  review: 'Morning review',
}

export const DAY_ENDS: Record<string, string> = {
  loss: 'Loss for the day',
  profit: 'Profit for the day',
  lock: 'Locked profit',
  stops: 'Stop losses hit',
  losses_in_row: 'Losing trades in a row',
  trades: 'Trades in the day',
  week: 'Loss for the week',
  total: 'Loss for all setups',
}
