import { describe, expect, it } from 'vitest'
import { savedSetup, settings } from '@/pages/stock-trading/setupFixture'
import { changesOf } from './strategyChanges'

const config = () => savedSetup(1, 'First').config
/** What changed when `change` was made to a strategy. */
function changedBy(change: (now: ReturnType<typeof config>) => void) {
  const now = config()
  change(now)
  return changesOf(settings, config(), now)
}
const values = (part: unknown) => part as Record<string, unknown>

describe('changesOf', () => {
  it('finds nothing in the same settings', () => {
    expect(changedBy(() => {})).toEqual([])
  })

  it('names a setting as its form does, with the choice in words', () => {
    expect(
      changedBy((now) => {
        now.quantity.risk = 900
        now.entry.candle = '15m'
        values(now.exits.stop).value = 2
      })
    ).toEqual([
      { what: 'Candle size', from: '5m', to: '15m' },
      { what: 'Stop loss, Distance', from: '1', to: '2' },
      { what: 'Quantity, Most to lose', from: '500', to: '900' },
    ])
  })

  it('says a part was turned on with what it is set to', () => {
    expect(
      changedBy((now) => {
        now.exits.target = { on: true, gain: 4 }
        now.exits.opposite.on = true
        now.exits.partial.on = true
      })
    ).toEqual([
      { what: 'Target', from: 'Off', to: 'Gain 4' },
      { what: 'Opposite signal', from: 'Off', to: 'Trend (Length 10)' },
      {
        what: 'Partial exit',
        from: 'Off',
        to: 'Gain 1, Part to sell 50; then the stop loss moves to the entry price',
      },
    ])
  })

  it('leaves out what a part that is off is set to, and a setting not in use', () => {
    expect(
      changedBy((now) => {
        values(now.exits.target).gain = 9
        values(now.exits.stop).atr_length = 20
        now.entry.limit_pct = 3
      })
    ).toEqual([])
  })

  it('shows a confirmation that was added, changed or removed', () => {
    expect(
      changedBy((now) => {
        now.entry.confirmations = [
          { rule: 'trend', values: { length: 20 }, candle: '15m' },
          { rule: 'strength', values: { above: 25 }, candle: '5m' },
        ]
      })
    ).toEqual([
      {
        what: 'Confirmation 1',
        from: 'Trend (Length 10, on 5m)',
        to: 'Trend (Length 20, on 15m)',
      },
      { what: 'Confirmation 2', from: 'None', to: 'Strength (Above 25, on 5m)' },
    ])
    const none = config()
    none.entry.confirmations = []
    expect(changesOf(settings, config(), none)).toEqual([
      { what: 'Confirmation 1', from: 'Trend (Length 10, on 5m)', to: 'None' },
    ])
  })
})
