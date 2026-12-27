import type { Chart, PriceLine, SeriesApi, SeriesMarkers } from 'openalgo-charts'
import { useEffect, useRef, useState } from 'react'
import type { DayPrices, TestTrade } from '@/api/trade-setups'
import { priceText } from '@/components/trade-desk/format'
import { useThemeStore } from '@/stores/themeStore'
import { candlesBy } from './playback'

interface Drawn {
  chart: Chart
  candles: SeriesApi
  marks: SeriesMarkers
  lines: PriceLine[]
  colours: { up: string; down: string; quiet: string }
}

interface ReplayChartProps {
  symbol: string
  prices: DayPrices
  trades: TestTrade[]
  clock: number
}

/**
 * A stock's minutes up to the replay's clock, with its trades marked. Each stock
 * and theme gets a chart of its own, because drawing on a destroyed one puts it
 * back on the page.
 */
export function ReplayChart(props: ReplayChartProps) {
  const mode = useThemeStore((state) => state.mode)
  const appMode = useThemeStore((state) => state.appMode)
  return (
    <DrawnChart
      key={`${props.symbol}-${mode}-${appMode}`}
      mode={mode}
      appMode={appMode}
      {...props}
    />
  )
}

type Theme = Pick<ReturnType<typeof useThemeStore.getState>, 'mode' | 'appMode'>

function DrawnChart({ symbol, prices, trades, clock, mode, appMode }: ReplayChartProps & Theme) {
  const host = useRef<HTMLDivElement | null>(null)
  const [drawn, setDrawn] = useState<Drawn | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    const container = host.current
    if (!container) return
    let disposed = false
    let made: Chart | null = null

    const build = async () => {
      // Loaded here, so the other Stock Trading pages do not carry the chart.
      const [core, theme] = await Promise.all([
        import('openalgo-charts'),
        import('@/lib/trading/chartTheme'),
      ])
      if (disposed) return
      const colours = theme.buildChartTheme(mode, appMode)
      made = core.createChart(container, {
        theme: colours,
        priceAxisWidth: 72,
        priceFormatter: priceText,
        ariaLabel: `${symbol}, 1-minute candles`,
        timezone: 'Asia/Kolkata',
        shortcuts: false,
        timeNavigator: false,
        branding: false,
      })
      const candles = made.addSeries('candlestick', {})
      setDrawn({
        chart: made,
        candles,
        marks: candles.createMarkers(),
        lines: [],
        colours: { up: colours.upColor, down: colours.downColor, quiet: colours.axisText },
      })
    }

    build().catch((error) => {
      console.error('The replay chart could not be drawn', error)
      if (!disposed) setFailed(true)
    })
    return () => {
      disposed = true
      made?.destroy()
    }
  }, [symbol, mode, appMode])

  useEffect(() => {
    if (!drawn) return
    const { chart, candles, marks, lines, colours } = drawn
    const shown = candlesBy(prices, clock)
    candles.setData(
      prices.time.slice(0, shown).map((time, at) => ({
        time,
        open: prices.open[at],
        high: prices.high[at],
        low: prices.low[at],
        close: prices.close[at],
      }))
    )
    const seen = trades.filter((trade) => trade.entry_time < clock)
    marks.setMarkers(
      seen
        .flatMap((trade) => {
          const bought = trade.side === 'buy'
          const fill = (time: number, buying: boolean, text: string) => ({
            time,
            position: buying ? ('belowBar' as const) : ('aboveBar' as const),
            shape: buying ? ('arrowUp' as const) : ('arrowDown' as const),
            size: 'small' as const,
            color: buying ? colours.up : colours.down,
            text,
          })
          return [
            fill(trade.entry_time, bought, bought ? 'Buy' : 'Sell'),
            ...trade.exits
              .filter((exit) => exit.time < clock)
              .map((exit) => fill(exit.time, !bought, 'Close')),
          ]
        })
        .sort((one, other) => one.time - other.time)
    )
    for (const line of lines.splice(0)) chart.removePrimitive(line)
    const open = seen.find((trade) => trade.exits[trade.exits.length - 1].time >= clock)
    if (open) {
      const levels: [string, number | null, string][] = [
        ['Entry', open.entry_price, colours.quiet],
        ['First stop loss', open.stop, colours.down],
        ['Target', open.target, colours.up],
      ]
      for (const [label, price, color] of levels) {
        if (price !== null)
          lines.push(
            chart.addPriceLine({ id: `replay-${label}`, price, color, label, lineStyle: 'dashed' })
          )
      }
    }
    chart.fitContent()
  }, [drawn, prices, trades, clock])

  if (failed) {
    return <p className="text-text-2 p-4 text-sm">The chart could not be drawn. Reload the page.</p>
  }
  return <div ref={host} className="relative h-80 w-full overflow-hidden" />
}
