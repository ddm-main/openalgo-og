import type { FilterConfig, FilterKey, FilterRule } from '@/api/stock-trading'
import { numberProblem, type Problem } from './problems'

/**
 * The form's own copy of the settings. Numbers are held as typed, so a field
 * can be empty while it is edited; `configFrom` refuses one that is not a
 * number rather than sending a zero.
 */
export interface FilterDraft {
  filters: Record<FilterKey, { on: boolean; values: Record<string, string> }>
  direction: FilterConfig['direction']
  scan_time: string
  last_entry_time: string
  recheck_minutes: string
}

export function draftFrom(config: FilterConfig): FilterDraft {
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

/** What is wrong with the filters that are on and the time between updates. */
export function wrongFilters(draft: FilterDraft, rules: FilterRule[]): Problem[] {
  const found = rules.flatMap(({ id, label, fields }): Problem[] => {
    const { on, values } = draft.filters[id]
    if (!on) return []
    return Object.entries(fields).flatMap(([name, limits]) => {
      const words = numberProblem(numberFrom(values[name]), limits)
      return words ? [{ field: `${id}.${name}`, name: label, words }] : []
    })
  })
  const words = numberProblem(numberFrom(draft.recheck_minutes), RECHECK)
  return words
    ? [...found, { field: 'recheck_minutes', name: 'Update the list every', words }]
    : found
}

/** The settings to send, or null while a number is missing. */
export function configFrom(draft: FilterDraft): FilterConfig | null {
  const recheck = numberFrom(draft.recheck_minutes)
  if (recheck === null) return null
  const filters: Record<string, FilterConfig['filters'][FilterKey]> = {}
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
