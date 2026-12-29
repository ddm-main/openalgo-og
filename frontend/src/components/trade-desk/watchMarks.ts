import type { SeriesMarker } from 'openalgo-charts'
import type { DeskTrade, Watch } from '@/api/trade-desk'

export interface MarkColours {
  up: string
  down: string
  quiet: string
}

const seconds = (iso: string): number => Date.parse(iso) / 1000

/** The start of the candle a moment fell in, or undefined before the first one. */
function candleOf(times: number[], moment: number): number | undefined {
  return times.filter((time) => time <= moment).at(-1)
}

function fillsOf(trade: DeskTrade): { at: string; buying: boolean; text: string }[] {
  const bought = trade.action === 'BUY'
  return [
    ...(trade.opened_at
      ? [{ at: trade.opened_at, buying: bought, text: bought ? 'Bought' : 'Sold' }]
      : []),
    ...(trade.closed_at ? [{ at: trade.closed_at, buying: !bought, text: 'Closed' }] : []),
  ]
}

/** The candles in view when the chart opens, with a little room after the newest one. */
export function openingRange(watch: Watch): { from: number; to: number } {
  const { time } = watch.candles
  const first = time.findIndex((at) => at >= watch.view_from)
  return { from: Math.max(0, first), to: time.length + 2 }
}

/** An arrow at every fill, and a quiet dot at every signal that was not traded. */
export function marksOf(watch: Watch, colours: MarkColours): SeriesMarker[] {
  const { time } = watch.candles
  const marks: SeriesMarker[] = watch.signals
    .filter((signal) => !signal.traded)
    .map((signal) => ({
      time: signal.time,
      position: signal.side === 'buy' ? 'belowBar' : 'aboveBar',
      shape: 'circle',
      size: 'tiny',
      color: colours.quiet,
      text: signal.side === 'buy' ? 'Buy signal' : 'Sell signal',
    }))
  for (const { at, buying, text } of watch.trades.flatMap(fillsOf)) {
    const candle = candleOf(time, seconds(at))
    if (candle === undefined) continue
    marks.push({
      time: candle,
      position: buying ? 'belowBar' : 'aboveBar',
      shape: buying ? 'arrowUp' : 'arrowDown',
      size: 'small',
      color: buying ? colours.up : colours.down,
      text,
    })
  }
  return marks.sort((one, other) => one.time - other.time)
}

/** The prices drawn across the chart: an open trade's levels, else where the next one starts. */
export function levelsOf(
  watch: Watch,
  colours: MarkColours
): { label: string; price: number; color: string }[] {
  const open = watch.trades.find((trade) => trade.opened_at && !trade.closed_at)
  const levels: [string, number | null | undefined, string][] = open
    ? [
        // An option's own price is not a price of its index's chart.
        ['Entry', open.symbol === watch.symbol ? open.entry_price : null, colours.quiet],
        ['Stop loss', open.stop, colours.down],
        ['Target', open.target, colours.up],
      ]
    : [
        ['Buys above', watch.next?.buy_above, colours.up],
        ['Sells below', watch.next?.sell_below, colours.down],
      ]
  return levels.flatMap(([label, price, color]) =>
    typeof price === 'number' ? [{ label, price, color }] : []
  )
}
