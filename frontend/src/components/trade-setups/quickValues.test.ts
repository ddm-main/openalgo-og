import { describe, expect, it } from 'vitest'
import type { SetupConfig } from '@/api/trade-setups'
import { quickly } from './quickValues'

const config = {
  entry: { trigger: { rule: 'supertrend', values: {} }, confirmations: [] },
  exits: {
    stop: { type: 'atr', value: 2, atr_length: 14, most_pct: 4 },
    target: { on: false, type: 'multiple', value: 2 },
    trail: { on: true, type: 'steps', start_pct: 1, distance_pct: 0.5, step_pct: 0.5 },
  },
  limits: { trades: { on: false, count: 5 }, loss: { rupees: 1500 } },
  quantity: { capital: 100_000, method: 'money', risk: 500, money: 20_000 },
  times: { square_off: '15:10' },
} as unknown as SetupConfig

describe('quickly', () => {
  it('changes nothing when nothing was typed', () => {
    expect(quickly(config, {})).toEqual(config)
  })

  it('sets each value the way it will be used, and leaves the rest', () => {
    const next = quickly(config, { stop: 4, target: 6, trail: 1.5, risk: 800, trades: 3 })
    expect(next).toEqual({
      ...config,
      exits: {
        stop: { type: 'percent', value: 4, atr_length: 14, most_pct: 4 },
        target: { on: true, type: 'percent', value: 6 },
        trail: { on: true, type: 'smooth', start_pct: 1, distance_pct: 1.5, step_pct: 0.5 },
      },
      limits: { trades: { on: true, count: 3 }, loss: { rupees: 1500 } },
      quantity: { capital: 100_000, method: 'risk', risk: 800, money: 20_000 },
    })
    // The saved strategy it started from is not touched.
    expect(config.exits.stop).toEqual({ type: 'atr', value: 2, atr_length: 14, most_pct: 4 })
  })

  it('turns the target and the trailing stop off at 0', () => {
    const { exits } = quickly(config, { target: 0, trail: 0 })
    expect(exits.target).toEqual({ on: false, type: 'multiple', value: 2 })
    expect(exits.trail).toMatchObject({ on: false, type: 'steps' })
  })
})
