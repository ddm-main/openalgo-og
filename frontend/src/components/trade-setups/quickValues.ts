import type { SetupConfig, Values } from '@/api/trade-setups'

/** What a quick change sets. Undefined leaves a strategy's own value as it is. */
export interface Quick {
  /** Percent of the price. */
  stop?: number
  /** Percent of the price, or 0 to turn the target off. */
  target?: number
  /** How far the stop loss stays behind the best price in percent, or 0 to turn it off. */
  trail?: number
  /** Rupees. */
  risk?: number
  /** Most trades in a day. */
  trades?: number
}

/** The part with these values, or as it was when a strategy of this kind does not have it. */
const withValues = (part: unknown, values: Values): unknown =>
  part === undefined ? part : { ...(part as Values), ...values }

/** A strategy with a quick change made to it. Everything else stays. */
export function quickly(config: SetupConfig, quick: Quick): SetupConfig {
  const { stop, target, trail, risk, trades } = quick
  const next = structuredClone(config)
  const { exits, limits } = next as unknown as Record<'exits' | 'limits', Record<string, unknown>>
  if (stop !== undefined) exits.stop = withValues(exits.stop, { type: 'percent', value: stop })
  if (target !== undefined) {
    exits.target = withValues(
      exits.target,
      target === 0 ? { on: false } : { on: true, type: 'percent', value: target }
    )
  }
  if (trail !== undefined) {
    exits.trail = withValues(
      exits.trail,
      trail === 0 ? { on: false } : { on: true, type: 'smooth', distance_pct: trail }
    )
  }
  if (risk !== undefined) next.quantity = { ...next.quantity, method: 'risk', risk }
  if (trades !== undefined) {
    limits.trades = withValues(limits.trades, { on: true, count: trades })
  }
  return next
}
