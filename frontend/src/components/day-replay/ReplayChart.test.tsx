import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { TestTrade } from '@/api/trade-setups'
import { render, waitFor } from '@/test/test-utils'
import { clockAt, opensAt } from './playback'
import { ReplayChart } from './ReplayChart'

const made = vi.hoisted(
  () => [] as { gone: boolean; drawnAfter: number; bars: number; lines: string[] }[]
)

vi.mock('openalgo-charts', async (original) => ({
  ...(await original<typeof import('openalgo-charts')>()),
  createChart: () => {
    const chart = { gone: false, drawnAfter: 0, bars: 0, lines: [] as string[] }
    made.push(chart)
    const draw = () => {
      if (chart.gone) chart.drawnAfter += 1
    }
    return {
      addSeries: () => ({
        setData: (bars: unknown[]) => {
          draw()
          chart.bars = bars.length
        },
        createMarkers: () => ({ setMarkers: draw }),
      }),
      addPriceLine: (line: { label: string }) => {
        draw()
        chart.lines.push(line.label)
      },
      removePrimitive: draw,
      fitContent: draw,
      destroy: () => {
        chart.gone = true
      },
    }
  },
}))

const DAY = '2026-12-24'
const minutes = [0, 1, 2].map((minute) => opensAt(DAY) + minute * 60)
const prices = {
  time: minutes,
  open: [1, 2, 3],
  high: [1, 2, 3],
  low: [1, 2, 3],
  close: [1, 2, 3],
  volume: [1, 1, 1],
}

const chart = (symbol: string, shown: number) => (
  <ReplayChart symbol={symbol} prices={{ ...prices }} trades={[]} clock={clockAt(DAY, shown)} />
)

describe('ReplayChart', () => {
  beforeEach(() => {
    made.length = 0
  })

  it('shows only the candles that had closed', async () => {
    const view = render(chart('AAA', 1))
    await waitFor(() => expect(made[0]?.bars).toBe(1))
    view.rerender(chart('AAA', 3))
    expect(made).toHaveLength(1)
    expect(made[0].bars).toBe(3)
  })

  it('never draws on a removed chart when the stock changes', async () => {
    const view = render(chart('AAA', 1))
    await waitFor(() => expect(made[0]?.bars).toBe(1))
    view.rerender(chart('BBB', 2))
    await waitFor(() => expect(made[1]?.bars).toBe(2))
    expect(made[0]).toMatchObject({ gone: true, drawnAfter: 0 })
  })

  it.each([
    ['AAA', ['Entry', 'First stop loss', 'Target']],
    ['NIFTY', ['Entry']],
  ])('draws the levels only when they are prices of this chart: judged on %s', async (on, drawn) => {
    const trade: TestTrade = {
      symbol: 'AAA',
      side: 'buy',
      entry_time: minutes[0],
      entry_price: 1,
      quantity: 1,
      stop: 25_000,
      target: 25_100,
      judged_on: on,
      exits: [{ time: minutes[2] + 600, price: 2, quantity: 1, reason: 'target' }],
      gross: 1,
      charges: 0,
      net: 1,
    }
    render(
      <ReplayChart
        symbol="AAA"
        prices={prices}
        trades={[trade]}
        clock={clockAt(DAY, 2)}
        byDay={false}
      />
    )
    await waitFor(() => expect(made[0]?.lines).toEqual(drawn))
  })
})
