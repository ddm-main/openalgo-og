// Wording and layout shared by the sandbox charges pages
// (/sandbox/commissions and /sandbox/calculator).
//
// Presentation only. Every figure these pages show is worked out by the
// server (sandbox/charges.py); nothing here computes a charge.

import type { ChargeBreakdown } from '@/api/sandbox-charges'
import { MISSING } from '@/lib/classes'

/** A money figure, or the missing-value mark when the server sent none. */
export type Money = (value: number | null | undefined) => string

/**
 * A page's currency format as a Money: a figure the server did not send reads
 * as the missing-value mark, never as 0.00.
 */
export function moneyOf(format: (value: number) => string): Money {
  return (value) => (value === undefined || value === null ? MISSING : format(value))
}

export interface ChargeLine {
  key: keyof ChargeBreakdown
  label: string
  short: string
}

/** The lines of a charge breakdown, in the order a contract note lists them. */
export const CHARGE_LINES: ChargeLine[] = [
  { key: 'brokerage', label: 'Brokerage', short: 'Brokerage' },
  { key: 'stt', label: 'STT / CTT', short: 'STT / CTT' },
  { key: 'exchange_charges', label: 'Exchange transaction charges', short: 'Exchange' },
  { key: 'sebi_charges', label: 'SEBI charges', short: 'SEBI' },
  { key: 'stamp_duty', label: 'Stamp duty', short: 'Stamp duty' },
  { key: 'gst', label: 'GST', short: 'GST' },
]

/** Whether a typed value is a number the brokerage plan can hold. */
export function isAmount(value: string): boolean {
  if (value.trim() === '') return false
  const number = Number(value)
  return Number.isFinite(number) && number >= 0
}

/**
 * A segment's brokerage in one sentence, as a pricing page would put it.
 *
 * Wording only. Which of the two is lower on a given trade is worked out by
 * the server when the trade fills.
 */
export function describePlan(flat: string, percent: string, money: Money): string {
  if (!isAmount(flat) || !isAmount(percent)) return 'Enter a number, 0 or above'
  const amount = Number(flat)
  const share = Number(percent)
  if (amount > 0 && share > 0) {
    return `${money(amount)} per executed order or ${share}% of the trade value, whichever is lower`
  }
  if (amount > 0) return `${money(amount)} per executed order`
  if (share > 0) return `${share}% of the trade value`
  return 'No brokerage'
}

/** The text colour for a profit, a loss, or neither: the theme's tones, so each look sets them. */
export function pnlColor(value: number): string {
  if (value > 0) return 'text-profit'
  if (value < 0) return 'text-loss'
  return ''
}
