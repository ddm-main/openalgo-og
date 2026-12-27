import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, waitFor } from '@/test/test-utils'
import { clockAt, opensAt } from './playback'
import { ReplayChart } from './ReplayChart'

const made = vi.hoisted(() => [] as { gone: boolean; drawnAfter: number; bars: number }[])

vi.mock('openalgo-charts', async (original) => ({
  ...(await original<typeof import('openalgo-charts')>()),
  createChart: () => {
    const chart = { gone: false, drawnAfter: 0, bars: 0 }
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
      addPriceLine: draw,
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
})
