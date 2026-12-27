import type { FilterKey, FilterRule, ListKind } from '@/api/stock-trading'
import { Input } from '@/components/ui/input'
import { Segmented } from '@/components/ui/segmented'
import { Switch } from '@/components/ui/switch'
import { INSET, MICRO, RULE_LINE } from '@/lib/classes'
import { cn } from '@/lib/utils'
import type { FilterDraft } from './filterDraft'

/**
 * Each number's words: what stands before the field, after it, and its full
 * name. Fields are drawn in this order, because the server sorts the names.
 */
const WORDS: Record<FilterKey, Record<string, { before: string; after: string; name: string }>> = {
  price: {
    min: { before: 'From ₹', after: '', name: 'Lowest price' },
    max: { before: 'to ₹', after: '', name: 'Highest price' },
  },
  day_change: { min_pct: { before: 'More than', after: '% up or down', name: 'Day change' } },
  volume: {
    times: { before: 'Above', after: '× the 30-day average', name: 'Volume times average' },
  },
  market_cap: { min_crore: { before: 'Above ₹', after: 'crore', name: 'Market cap in crore' } },
  gap: { min_pct: { before: 'More than', after: '% from the last close', name: 'Gap at open' } },
  year_range: {
    within_pct: {
      before: 'Within',
      after: '% of it',
      name: 'Distance from the 52-week high or low',
    },
  },
  traded_value: {
    min_crore: { before: 'Above ₹', after: 'crore a day', name: 'Average traded value in crore' },
  },
  moving_average: {
    days: { before: 'Beyond the', after: '-day average price', name: 'Moving average days' },
  },
  trend: {
    min_pct: { before: 'Moved more than', after: '%', name: 'Trend in percent' },
    days: { before: 'over', after: 'trading days', name: 'Trend days' },
  },
  delivery: {
    min_pct: {
      before: 'More than',
      after: '% of the last trading day was delivered',
      name: 'Delivery percentage',
    },
  },
  pe: { max: { before: 'At most', after: 'in your company figures file', name: 'Highest P/E' } },
  fno_only: {},
}

const DIRECTIONS = [
  { value: 'both', label: 'Buy and sell' },
  { value: 'buy', label: 'Buy only' },
  { value: 'sell', label: 'Sell only' },
]

const FIELD = 'h-11 md:h-9 xl:h-8'

export function FilterForm({
  kind,
  rules,
  draft,
  onChange,
}: {
  kind: ListKind
  rules: FilterRule[]
  draft: FilterDraft
  onChange: (draft: FilterDraft) => void
}) {
  const setFilter = (key: FilterKey, change: Partial<FilterDraft['filters'][FilterKey]>) =>
    onChange({
      ...draft,
      filters: { ...draft.filters, [key]: { ...draft.filters[key], ...change } },
    })

  return (
    <div>
      <ul>
        {rules.map((rule) => {
          const { on, values } = draft.filters[rule.id]
          return (
            <li
              key={rule.id}
              className={cn(
                'flex min-h-11 flex-wrap items-center gap-x-4 gap-y-2 border-b py-2',
                RULE_LINE,
                INSET
              )}
            >
              <label className="flex w-64 items-center gap-3 text-sm font-medium">
                <Switch checked={on} onCheckedChange={(next) => setFilter(rule.id, { on: next })} />
                {rule.label}
              </label>
              <div className="text-text-2 flex flex-wrap items-center gap-2 text-sm">
                {Object.entries(WORDS[rule.id]).map(([name, words]) => {
                  const limits = rule.fields[name]
                  return (
                    <span key={name} className="flex items-center gap-2">
                      {words.before}
                      <Input
                        type="number"
                        inputMode="decimal"
                        aria-label={words.name}
                        className={cn(FIELD, 'w-24 font-mono')}
                        min={limits.min}
                        max={limits.max}
                        step={limits.whole ? 1 : 'any'}
                        disabled={!on}
                        value={values[name]}
                        onChange={(event) =>
                          setFilter(rule.id, {
                            values: { ...values, [name]: event.target.value },
                          })
                        }
                      />
                      {words.after}
                    </span>
                  )
                })}
              </div>
            </li>
          )
        })}
      </ul>
      {kind === 'stock' ? (
        <div className={cn('flex flex-wrap items-end gap-x-6 gap-y-3 py-3', INSET)}>
          <div className="flex flex-col gap-1">
            <span className={MICRO}>List stocks to</span>
            <Segmented
              aria-label="List stocks to"
              value={draft.direction}
              options={DIRECTIONS}
              onValueChange={(value) =>
                onChange({ ...draft, direction: value as FilterDraft['direction'] })
              }
            />
          </div>
          <label className="flex flex-col gap-1">
            <span className={MICRO}>Scan at</span>
            <Input
              type="time"
              className={cn(FIELD, 'w-32')}
              value={draft.scan_time}
              onChange={(event) => onChange({ ...draft, scan_time: event.target.value })}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className={MICRO}>Check again every (minutes)</span>
            <Input
              type="number"
              min={5}
              max={120}
              className={cn(FIELD, 'w-32 font-mono')}
              value={draft.recheck_minutes}
              onChange={(event) => onChange({ ...draft, recheck_minutes: event.target.value })}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className={MICRO}>Stop adding stocks at</span>
            <Input
              type="time"
              className={cn(FIELD, 'w-32')}
              value={draft.last_entry_time}
              onChange={(event) => onChange({ ...draft, last_entry_time: event.target.value })}
            />
          </label>
        </div>
      ) : null}
    </div>
  )
}
