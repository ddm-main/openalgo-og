import type { Chart, PriceLine, SeriesApi, SeriesMarkers } from 'openalgo-charts'
import { useEffect, useRef, useState } from 'react'
import type { Watch } from '@/api/trade-desk'
import { useThemeStore } from '@/stores/themeStore'
import { priceText } from './format'
import { levelsOf, type MarkColours, marksOf, openingRange } from './watchMarks'

interface Drawn {
  chart: Chart
  candles: SeriesApi
  lines: SeriesApi[]
  marks: SeriesMarkers
  levels: Set<PriceLine>
  colours: MarkColours
}

const LINE_COLOURS = 5

/** The colour of a strategy's line by its place, the same on the chart and in its legend. */
export const lineToken = (place: number): string => `--chart-${(place % LINE_COLOURS) + 1}`

/**
 * A stock's candles with a strategy's own lines, signals and trades. A chart is made for each
 * stock, strategy, day and theme, because drawing on a destroyed one puts it back on the page.
 */
export function WatchChart({ watch }: { watch: Watch }) {
  const mode = useThemeStore((state) => state.mode)
  const appMode = useThemeStore((state) => state.appMode)
  // A strategy changed while its chart is open may have other lines.
  const lines = watch.lines.map((line) => line.label).join('|')
  return (
    <DrawnWatch
      key={[watch.symbol, watch.strategy, watch.day, watch.minutes, lines, mode, appMode].join()}
      watch={watch}
      mode={mode}
      appMode={appMode}
    />
  )
}

type Theme = Pick<ReturnType<typeof useThemeStore.getState>, 'mode' | 'appMode'>

function DrawnWatch({ watch, mode, appMode }: { watch: Watch } & Theme) {
  const host = useRef<HTMLDivElement | null>(null)
  const [drawn, setDrawn] = useState<Drawn | null>(null)
  const [failed, setFailed] = useState(false)
  const label = `${watch.symbol} as ${watch.strategy} sees it`
  // The lines keep their places while this chart lives: another set makes another chart.
  const [panes] = useState(() => watch.lines.map((line) => line.pane))

  useEffect(() => {
    const container = host.current
    if (!container) return
    let disposed = false
    let made: Chart | null = null

    const build = async () => {
      const [core, theme] = await Promise.all([
        import('openalgo-charts'),
        import('@/lib/trading/chartTheme'),
      ])
      if (disposed) return
      const colours = theme.buildChartTheme(mode, appMode)
      const chart = core.createChart(container, {
        theme: colours,
        priceAxisWidth: 72,
        priceFormatter: priceText,
        ariaLabel: label,
        timezone: 'Asia/Kolkata',
        shortcuts: false,
        timeNavigator: false,
        branding: false,
      })
      made = chart
      const candles = chart.addSeries('candlestick', {})
      const lower = [...new Set(panes.filter((pane) => pane !== 'price'))]
      const lines = panes.map((pane, place) =>
        chart.addSeries('line', {
          paneIndex: pane === 'price' ? 0 : lower.indexOf(pane) + 1,
          style: { color: theme.token(lineToken(place)), lineWidth: 1.5 },
        })
      )
      if (lower.length > 0) chart.setPaneWeight(0, 3)
      setDrawn({
        chart,
        candles,
        lines,
        marks: candles.createMarkers(),
        levels: new Set(),
        colours: { up: colours.upColor, down: colours.downColor, quiet: colours.axisText },
      })
    }

    build().catch((error) => {
      console.error('The strategy chart could not be drawn', error)
      if (!disposed) setFailed(true)
    })
    return () => {
      disposed = true
      made?.destroy()
    }
  }, [label, panes, mode, appMode])

  useEffect(() => {
    if (!drawn) return
    const { chart, candles, lines, marks, levels, colours } = drawn
    const { time, open, high, low, close } = watch.candles
    candles.setData(
      time.map((at, index) => ({
        time: at,
        open: open[index],
        high: high[index],
        low: low[index],
        close: close[index],
      }))
    )
    lines.forEach((line, place) => {
      line.setData(
        watch.lines[place].values.map((value, index) =>
          value === null ? { time: time[index] } : { time: time[index], value }
        )
      )
    })
    marks.setMarkers(marksOf(watch, colours))
    for (const level of levels) chart.removePrimitive(level)
    levels.clear()
    for (const level of levelsOf(watch, colours)) {
      levels.add(chart.addPriceLine({ id: `watch-${level.label}`, lineStyle: 'dashed', ...level }))
    }
  }, [drawn, watch])

  // Once, so a trader who has moved the chart is not moved back by each new candle.
  const placed = useRef<Drawn | null>(null)
  useEffect(() => {
    if (!drawn || placed.current === drawn) return
    placed.current = drawn
    drawn.chart.setVisibleLogicalRange(openingRange(watch))
  }, [drawn, watch])

  if (failed) {
    return <p className="text-text-2 p-4 text-sm">The chart could not be drawn. Reload the page.</p>
  }
  return <div ref={host} className="relative h-[60vh] min-h-96 w-full overflow-hidden" />
}
