import type { SavedSetup, Setting, SetupSettings } from '@/api/trade-setups'

const setting = (id: string, label: string, changes: Partial<Setting> = {}): Setting => ({
  id,
  label,
  kind: 'number',
  default: 1,
  min: 0,
  max: 100,
  whole: false,
  unit: '',
  choices: [],
  when: null,
  ...changes,
})

const choice = (id: string, label: string, values: string[]): Setting =>
  setting(id, label, {
    kind: 'choice',
    default: values[0],
    choices: values.map((value) => ({ value, label: value })),
  })

const on = setting('on', 'On', { kind: 'switch', default: false })

/** A small form of the kind the server describes: one of everything. */
export const settings: SetupSettings = {
  entry: [
    choice('candle', 'Candle size', ['5m', '15m']),
    choice('direction', 'Trade', ['both', 'buy']),
    setting('needed', 'Confirmations needed', { default: 0 }),
    choice('order', 'Order', ['market', 'limit']),
    setting('limit_pct', 'At most beyond', { when: { field: 'order', values: ['limit'] } }),
    choice('stocks', 'Stocks', ['filters', 'chosen']),
    setting('symbols', 'Names', {
      kind: 'symbols',
      default: '',
      when: { field: 'stocks', values: ['chosen'] },
    }),
    setting('most_run_pct', 'Skip past', { default: 0 }),
    setting('with_nifty', 'With NIFTY', { kind: 'switch', default: false }),
  ],
  rules: [
    {
      id: 'cross',
      label: 'Crossover',
      detail: 'Lines cross.',
      trigger: true,
      fields: [
        setting('fast', 'Fast length', { default: 10 }),
        setting('slow', 'Slow length', { default: 50 }),
      ],
    },
    {
      id: 'trend',
      label: 'Trend',
      detail: 'It turns.',
      trigger: true,
      fields: [setting('length', 'Length', { default: 10 })],
    },
    {
      id: 'strength',
      label: 'Strength',
      detail: 'It is strong.',
      trigger: false,
      fields: [setting('above', 'Above', { default: 20 })],
    },
  ],
  exits: [
    {
      id: 'stop',
      label: 'Stop loss',
      detail: 'Always on.',
      fields: [
        choice('type', 'Set by', ['percent', 'atr']),
        setting('value', 'Distance'),
        setting('atr_length', 'ATR length', {
          default: 14,
          when: { field: 'type', values: ['atr'] },
        }),
      ],
    },
    {
      id: 'target',
      label: 'Target',
      detail: '',
      fields: [on, setting('gain', 'Gain', { default: 2 })],
    },
  ],
  partial: [setting('at_pct', 'Gain'), setting('share_pct', 'Part to sell', { default: 50 })],
  limits: [
    {
      id: 'loss',
      label: 'Loss for the day',
      detail: '',
      fields: [
        setting('rupees', 'Stop after losing', { default: 1500, min: 1, max: 100000 }),
        choice('at_limit', 'Open trades then', ['keep', 'close']),
      ],
    },
  ],
  quantity: [setting('risk', 'Most to lose', { default: 500, max: 10000 })],
  times: [
    setting('square_off', 'Close every trade at', { kind: 'time', default: '15:10' }),
    setting('skip_dates', 'Do not trade on', { kind: 'dates', default: '' }),
  ],
  option: null,
  most_confirmations: 2,
  most_partial_exits: 2,
}

export function savedSetup(id: number, name: string): SavedSetup {
  return {
    id,
    name,
    hidden: false,
    updated_at: '2026-12-26T10:00:00+05:30',
    config: {
      entry: {
        candle: '5m',
        direction: 'both',
        needed: 0,
        most_run_pct: 0,
        with_nifty: false,
        order: 'market',
        limit_pct: 1,
        stocks: 'filters',
        symbols: '',
        trigger: { rule: 'cross', values: { fast: 10, slow: 50 } },
        confirmations: [{ rule: 'trend', values: { length: 10 }, candle: '5m' }],
      },
      exits: {
        stop: { type: 'percent', value: 1, atr_length: 14 },
        target: { on: false, gain: 2 },
        opposite: { on: false, rule: 'trend', values: { length: 10 } },
        partial: { on: false, parts: [{ at_pct: 1, share_pct: 50 }], stop_to_entry: true },
      },
      limits: { loss: { rupees: 1500, at_limit: 'keep' } },
      quantity: { risk: 500 },
      times: { square_off: '15:10', skip_dates: '' },
    },
  }
}
