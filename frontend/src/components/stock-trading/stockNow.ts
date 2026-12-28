import type { DayStock } from '@/api/stock-trading'
import type { Desk, DeskTrade } from '@/api/trade-desk'
import { EXITS } from '@/components/trade-desk/words'
import { KINDS_OF } from './holds'

export interface StockNow {
  /** What is happening with it, in a few words. */
  words: string
  /** Why it was not traded, as the strategy said it last. */
  why?: string
}

/** Whether a sentence names a stock. */
export const isAbout = (text: string, symbol: string): boolean =>
  text.split(/[\s,:]+/).some((word) => word === symbol || word === `${symbol}.`)

const openWords = (trade: DeskTrade): string =>
  trade.status === 'opening'
    ? 'Order sent'
    : `${trade.action === 'BUY' ? 'Bought' : 'Sold'} ${trade.held}, trade open`

/** What today's strategies are doing with a listed stock. */
export function nowOf(stock: DayStock, desk: Desk): StockNow {
  const { symbol } = stock
  const held = desk.open.find((trade) => trade.signal_symbol === symbol)
  if (held) return { words: openWords(held) }
  if (desk.ordered.includes(symbol)) return { words: 'Your order is being placed' }
  const last = desk.closed.find((trade) => trade.signal_symbol === symbol)
  if (last) {
    const reason = EXITS[last.exit_reason ?? '']
    return { words: reason ? `Closed: ${reason.toLowerCase()}` : 'Closed' }
  }
  if (stock.removed) return { words: 'Not watched' }
  const watching = desk.runs.filter(
    ({ kind, status }) => status === 'on' && KINDS_OF[stock.hold].some((each) => each === kind)
  )
  if (watching.length === 0) return { words: 'No strategy is running for it' }
  const why = desk.events.find(({ text }) => isAbout(text, symbol))?.text
  if (watching.every((run) => run.blocked)) return { words: 'Not watched now', why }
  if (watching.every((run) => run.ended)) return { words: 'No more trades today', why }
  if (desk.over) return { words: why ? 'Not traded today' : 'No signal today', why }
  return { words: 'Waiting for a signal', why }
}
