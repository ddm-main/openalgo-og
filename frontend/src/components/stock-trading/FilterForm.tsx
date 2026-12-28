import type { FilterConfig, FilterKey, FilterRule, ListKind } from '@/api/stock-trading'
import { Input } from '@/components/ui/input'
import { Segmented } from '@/components/ui/segmented'
import { Switch } from '@/components/ui/switch'
import { INSET, MICRO, RULE_LINE } from '@/lib/classes'
import { cn } from '@/lib/utils'
import { Marked, More } from './FormParts'
import { draftsFrom, type FilterDrafts, filterOf, type OneDraft } from './filterDraft'
import { Section } from './Section'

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
  strongest: { most: { before: 'The best', after: 'stocks', name: 'Most swing stocks' } },
  falling_today: {
    max_pct: {
      before: 'Leave out a stock down more than',
      after: '% today',
      name: 'Largest fall today',
    },
  },
}

const DIRECTIONS = [
  { value: 'both', label: 'Buy and sell' },
  { value: 'buy', label: 'Buy only' },
  { value: 'sell', label: 'Sell only' },
]

const FIELD = 'h-11 md:h-9 xl:h-8'

/** One filter: its switch, and its numbers while it is on. */
function FilterRow({
  rule,
  place,
  filter,
  onChange,
}: {
  rule: FilterRule
  place: string
  filter: OneDraft
  onChange: (change: Partial<OneDraft>) => void
}) {
  const { on, values } = filter
  return (
    <li
      className={cn(
        'flex min-h-11 flex-wrap items-center gap-x-4 gap-y-2 border-b py-2 last:border-b-0',
        RULE_LINE,
        INSET
      )}
    >
      <label className="flex w-64 items-center gap-3 text-sm font-medium">
        <Switch checked={on} onCheckedChange={(next) => onChange({ on: next })} />
        {rule.label}
      </label>
      {on ? (
        <div className="text-text-2 flex flex-wrap items-center gap-2 text-sm">
          {Object.entries(WORDS[rule.id]).map(([name, words]) => (
            <Marked
              key={name}
              field={`${place}.${name}`}
              className="flex flex-wrap items-center gap-2"
            >
              {words.before}
              <Input
                type="number"
                inputMode="decimal"
                aria-label={words.name}
                className={cn(FIELD, 'w-24 font-mono')}
                min={rule.fields[name].min}
                max={rule.fields[name].max}
                step={rule.fields[name].whole ? 1 : 'any'}
                value={values[name]}
                onChange={(event) =>
                  onChange({ values: { ...values, [name]: event.target.value } })
                }
              />
              {words.after}
            </Marked>
          ))}
        </div>
      ) : null}
    </li>
  )
}

type Saved = Record<ListKind, FilterConfig>

/** Some of the filters: those that are on, and the rest behind one line. */
function FilterRows({
  kind,
  rules,
  saved,
  drafts,
  more,
  onChange,
}: {
  kind: ListKind
  rules: FilterRule[]
  /** As last saved, so a filter stays where it is while it is turned on and off. */
  saved: Saved
  drafts: FilterDrafts
  /** The name of the line the others are behind. */
  more: string
  onChange: (drafts: FilterDrafts) => void
}) {
  const setFilter = (rule: FilterRule, change: Partial<OneDraft>) => {
    const next = { ...filterOf(drafts[kind], rule.id), ...change }
    // Its numbers are out of sight while it is off, so a wrong one must not wait there.
    if (change.on === false) next.values = filterOf(draftsFrom(saved)[kind], rule.id).values
    const put = (each: ListKind) => ({
      ...drafts[each],
      filters: { ...drafts[each].filters, [rule.id]: next },
    })
    onChange(
      rule.shared ? { stock: put('stock'), swing: put('swing') } : { ...drafts, [kind]: put(kind) }
    )
  }
  const placeOf = (id: FilterKey) => (kind === 'swing' ? `swing.${id}` : id)
  const rowOf = (rule: FilterRule) => (
    <FilterRow
      key={rule.id}
      rule={rule}
      place={placeOf(rule.id)}
      filter={filterOf(drafts[kind], rule.id)}
      onChange={(change) => setFilter(rule, change)}
    />
  )
  const off = rules.filter(({ id }) => !saved[kind].filters[id]?.on)
  const turnedOn = off.filter(({ id }) => filterOf(drafts[kind], id).on).length
  return (
    <>
      <ul>{rules.filter((rule) => !off.includes(rule)).map(rowOf)}</ul>
      {off.length > 0 ? (
        <More
          title={more}
          note={turnedOn > 0 ? `${turnedOn} on` : `${off.length}, all off`}
          places={off.map(({ id }) => placeOf(id))}
        >
          <ul>{off.map(rowOf)}</ul>
        </More>
      ) : null}
    </>
  )
}

/** The side, and when the stocks for the same day are found. */
function ScanTimes({
  times,
  onChange,
}: {
  times: FilterDrafts['stock']
  onChange: (times: FilterDrafts['stock']) => void
}) {
  return (
    <div className={cn('flex flex-wrap items-end gap-x-6 gap-y-3 border-t py-3', RULE_LINE, INSET)}>
      <div className="flex flex-col gap-1">
        <span className={MICRO}>List stocks to</span>
        <Segmented
          aria-label="List stocks to"
          value={times.direction}
          options={DIRECTIONS}
          onValueChange={(value) =>
            onChange({ ...times, direction: value as FilterDrafts['stock']['direction'] })
          }
        />
      </div>
      <Marked field="scan_time" className="flex flex-col gap-1">
        <label className="flex flex-col gap-1">
          <span className={MICRO}>Scan at</span>
          <Input
            type="time"
            className={cn(FIELD, 'w-32')}
            value={times.scan_time}
            onChange={(event) => onChange({ ...times, scan_time: event.target.value })}
          />
        </label>
      </Marked>
      <Marked field="recheck_minutes" className="flex flex-col gap-1">
        <label className="flex flex-col gap-1">
          <span className={MICRO}>Update the list every (minutes)</span>
          <Input
            type="number"
            min={5}
            max={120}
            className={cn(FIELD, 'w-32 font-mono')}
            value={times.recheck_minutes}
            onChange={(event) => onChange({ ...times, recheck_minutes: event.target.value })}
          />
        </label>
      </Marked>
      <Marked field="last_entry_time" className="flex flex-col gap-1">
        <label className="flex flex-col gap-1">
          <span className={MICRO}>Last update at</span>
          <Input
            type="time"
            className={cn(FIELD, 'w-32')}
            value={times.last_entry_time}
            onChange={(event) => onChange({ ...times, last_entry_time: event.target.value })}
          />
        </label>
      </Marked>
    </div>
  )
}

/** Every filter once: those for all stocks, then what each kind of trade needs besides. */
export function FilterForm({
  rules,
  saved,
  drafts,
  onChange,
}: {
  rules: Record<ListKind, FilterRule[]>
  saved: Saved
  drafts: FilterDrafts
  onChange: (drafts: FilterDrafts) => void
}) {
  const same = { saved, drafts, onChange }
  const own = (kind: ListKind) => rules[kind].filter((rule) => !rule.shared)
  return (
    <>
      <Section title="Every stock">
        <FilterRows
          {...same}
          kind="stock"
          rules={rules.stock.filter((rule) => rule.shared)}
          more="More for every stock"
        />
      </Section>
      <Section title="Same day" detail="For trades closed the same day.">
        <FilterRows {...same} kind="stock" rules={own('stock')} more="More for same day" />
        <ScanTimes times={drafts.stock} onChange={(stock) => onChange({ ...drafts, stock })} />
      </Section>
      <Section
        title="Swing"
        detail="For trades kept for some days. Found at 8:00 am, then checked against today's prices."
      >
        <FilterRows {...same} kind="swing" rules={own('swing')} more="More for swing" />
      </Section>
    </>
  )
}
