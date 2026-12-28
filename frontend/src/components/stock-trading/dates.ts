/** Dates are YYYY-MM-DD and months YYYY-MM, as the server sends them. */

const zone = { timeZone: 'UTC' } as const
const long = new Intl.DateTimeFormat('en-IN', {
  weekday: 'short',
  day: 'numeric',
  month: 'short',
  year: 'numeric',
  ...zone,
})
const full = new Intl.DateTimeFormat('en-IN', {
  day: 'numeric',
  month: 'long',
  year: 'numeric',
  ...zone,
})
const short = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short', ...zone })
const monthName = new Intl.DateTimeFormat('en-IN', { month: 'long', year: 'numeric', ...zone })

/** Thu, 24 Dec, 2026 */
export const dayText = (date: string): string => long.format(new Date(date))
/** 24 December 2026 */
export const fullDayText = (date: string): string => full.format(new Date(date))
/** 24 Dec */
export const shortDayText = (date: string): string => short.format(new Date(date))
/** 21 Dec to 24 Dec 2026, with both years when they differ. */
export function spanText(from: string, to: string): string {
  const year = (date: string) => date.slice(0, 4)
  const first = year(from) === year(to) ? shortDayText(from) : `${shortDayText(from)} ${year(from)}`
  return `${first} to ${shortDayText(to)} ${year(to)}`
}
export const monthText = (month: string): string => monthName.format(new Date(`${month}-01`))

export const monthOf = (date: string): string => date.slice(0, 7)

/** The month `by` months after one, or before it. */
export function shiftMonth(month: string, by: number): string {
  const first = new Date(`${month}-01`)
  first.setUTCMonth(first.getUTCMonth() + by)
  return first.toISOString().slice(0, 7)
}

/** A month's weeks from Monday, each of seven dates; null where the week is in another month. */
export function weeksOf(month: string): (string | null)[][] {
  const first = new Date(`${month}-01`)
  const days = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0)).getUTCDate()
  const before = (first.getUTCDay() + 6) % 7
  const cells: (string | null)[] = [
    ...Array<null>(before).fill(null),
    ...Array.from({ length: days }, (_, at) => `${month}-${String(at + 1).padStart(2, '0')}`),
  ]
  while (cells.length % 7 !== 0) cells.push(null)
  return Array.from({ length: cells.length / 7 }, (_, week) => cells.slice(week * 7, week * 7 + 7))
}
