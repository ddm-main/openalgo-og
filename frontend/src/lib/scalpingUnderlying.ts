import type { OptionChainResponse } from '@/types/scalping'

/**
 * The symbol whose live price is the underlying's: the index or stock spot, or the future
 * on MCX and CDS. Empty until the option chain names it. The options exchange is not a
 * stand-in: NIFTY trades on NSE_INDEX, and asking the broker for NIFTY on NFO finds nothing.
 */
export function underlyingFeed(
  chain: Pick<OptionChainResponse, 'underlying_symbol' | 'underlying_exchange'> | undefined
): { symbol: string; exchange: string } {
  if (!chain?.underlying_symbol || !chain.underlying_exchange) return { symbol: '', exchange: '' }
  return { symbol: chain.underlying_symbol, exchange: chain.underlying_exchange }
}
