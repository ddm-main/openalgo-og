import type {
  FilterConfig,
  FilterKey,
  FilterRule,
  FilterValues,
  ListKind,
} from '@/api/stock-trading'
import { numberProblem, type Problem } from './problems'

/** One filter's switch, and its numbers as typed. */
export interface OneDraft {
  on: boolean
  values: Record<string, string>
}

/** Both sets of filters. One that is shared stands in each of them, always the same. */
export type FilterDrafts = Record<ListKind, FilterDraft>

/**
 * The form's own copy of the settings. Numbers are held as typed, so a field
 * can be empty while it is edited; `configFrom` refuses one that is not a
 * number rather than sending a zero.
 */
export interface FilterDraft {
  filters: Partial<Record<FilterKey, OneDraft>>
  direction: FilterConfig['direction']
  scan_time: string
  last_entry_time: string
  recheck_minutes: string
}

function draftFrom(config: FilterConfig): FilterDraft {
  const filters = Object.fromEntries(
    Object.entries(config.filters).map(([key, { on, ...numbers }]) => [
      key,
      {
        on,
        values: Object.fromEntries(
          Object.entries(numbers).map(([name, value]) => [name, String(value)])
        ),
      },
    ])
  ) as FilterDraft['filters']
  return { ...config, filters, recheck_minutes: String(config.recheck_minutes) }
}

function numberFrom(text: string): number | null {
  const value = Number(text)
  return text.trim() !== '' && Number.isFinite(value) ? value : null
}

const RECHECK = { min: 5, max: 120, whole: true }

/** A filter that has rules is always in the draft, because the server sends both together. */
export function filterOf(draft: FilterDraft, key: FilterKey): OneDraft {
  const found = draft.filters[key]
  if (!found) throw new Error('The filters could not be read. Reload the page.')
  return found
}

/** What is wrong with the filters that are on, and with the time between updates. */
export function wrongFilters(
  drafts: FilterDrafts,
  rules: Record<ListKind, FilterRule[]>
): Problem[] {
  const wrongIn = (kind: ListKind, asked: FilterRule[], place: string): Problem[] =>
    asked.flatMap(({ id, label, fields }) => {
      const { on, values } = filterOf(drafts[kind], id)
      if (!on) return []
      return Object.entries(fields).flatMap(([name, limits]) => {
        const words = numberProblem(numberFrom(values[name]), limits)
        return words ? [{ field: `${place}${id}.${name}`, name: label, words }] : []
      })
    })
  const words = numberProblem(numberFrom(drafts.stock.recheck_minutes), RECHECK)
  return [
    ...wrongIn('stock', rules.stock, ''),
    ...(words ? [{ field: 'recheck_minutes', name: 'Update the list every', words }] : []),
    ...wrongIn(
      'swing',
      rules.swing.filter((rule) => !rule.shared),
      'swing.'
    ),
  ]
}

/** The settings to send, or null while a number is missing. */
function configFrom(draft: FilterDraft): FilterConfig | null {
  const recheck = numberFrom(draft.recheck_minutes)
  if (recheck === null) return null
  const filters: Record<string, FilterValues> = {}
  for (const [key, { on, values }] of Object.entries(draft.filters)) {
    const numbers: Record<string, number> = {}
    for (const [name, text] of Object.entries(values)) {
      const value = numberFrom(text)
      if (value === null) return null
      numbers[name] = value
    }
    filters[key] = { ...numbers, on }
  }
  return {
    filters: filters as FilterConfig['filters'],
    direction: draft.direction,
    scan_time: draft.scan_time,
    last_entry_time: draft.last_entry_time,
    recheck_minutes: recheck,
  }
}

export const draftsFrom = (configs: Record<ListKind, FilterConfig>): FilterDrafts => ({
  stock: draftFrom(configs.stock),
  swing: draftFrom(configs.swing),
})

/** Both sets to send, or null while a number is missing. */
export function configsFrom(drafts: FilterDrafts): Record<ListKind, FilterConfig> | null {
  const [stock, swing] = [configFrom(drafts.stock), configFrom(drafts.swing)]
  return stock && swing ? { stock, swing } : null
}
