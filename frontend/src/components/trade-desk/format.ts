const zone = { timeZone: 'Asia/Kolkata' } as const

const paise = new Intl.NumberFormat('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const clock = new Intl.DateTimeFormat('en-IN', { hour: 'numeric', minute: '2-digit', ...zone })
const dayClock = new Intl.DateTimeFormat('en-IN', {
  day: 'numeric',
  month: 'short',
  hour: 'numeric',
  minute: '2-digit',
  ...zone,
})

/** Whole rupees with their sign, such as ₹1,00,000. */
export const rupees = new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
  maximumFractionDigits: 0,
})

export const priceText = (value: number): string => paise.format(value)
export const timeText = (iso: string): string => clock.format(new Date(iso))
export const dayTimeText = (iso: string): string => dayClock.format(new Date(iso))

/** A typed number, null for an empty field, or NaN when it is not a number above zero. */
export function typedNumber(text: string): number | null {
  if (text.trim() === '') return null
  const value = Number(text)
  return Number.isFinite(value) && value > 0 ? value : Number.NaN
}
