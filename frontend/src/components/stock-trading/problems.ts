import { createContext, useContext } from 'react'

/** Something wrong in a form of settings, and where. */
export interface Problem {
  /** The setting, such as `exits.stop.value`, or null when no one setting is at fault. */
  field: string | null
  /** What to do, in one line beside the setting. */
  words: string
  /** The setting's name, for a line that stands away from it; left out when the words name it. */
  name?: string
}

const whole = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 3 })

/** What is wrong with a number, or null when it can be used. */
export function numberProblem(
  value: unknown,
  limits: { min: number; max: number; whole: boolean }
): string | null {
  if (typeof value !== 'number') return 'Enter a number here.'
  if (limits.whole && !Number.isInteger(value)) return 'Enter a whole number here.'
  if (value >= limits.min && value <= limits.max) return null
  return `Enter a number from ${whole.format(limits.min)} to ${whole.format(limits.max)}.`
}

/** The problems of the form around a setting. */
export const Problems = createContext<Problem[]>([])

/** What is wrong with the setting at this place, or null. */
export function useProblemAt(place: string): string | null {
  return useContext(Problems).find((problem) => problem.field === place)?.words ?? null
}

/** Whether something is wrong at one of these places or inside it. */
export function useProblemWithin(places: string[]): boolean {
  return useContext(Problems).some(({ field }) =>
    places.some((place) => field === place || field?.startsWith(`${place}.`))
  )
}

/** Bring a setting on the page into view, ready to be changed. */
export function goToField(field: string): void {
  const place = document.querySelector<HTMLElement>(`[data-field="${field}"]`)
  place?.scrollIntoView?.({ block: 'center' })
  place?.querySelector<HTMLElement>('input, select, button')?.focus({ preventScroll: true })
}
