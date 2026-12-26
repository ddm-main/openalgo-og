import { describe, expect, it } from 'vitest'
import { underlyingFeed } from './scalpingUnderlying'

describe('underlyingFeed', () => {
  it('names nothing until the option chain has loaded', () => {
    expect(underlyingFeed(undefined)).toEqual({ symbol: '', exchange: '' })
  })

  it('takes the symbol and exchange the chain names', () => {
    expect(
      underlyingFeed({ underlying_symbol: 'NIFTY', underlying_exchange: 'NSE_INDEX' })
    ).toEqual({ symbol: 'NIFTY', exchange: 'NSE_INDEX' })
  })

  it('names nothing when the chain could not say which exchange', () => {
    expect(underlyingFeed({ underlying_symbol: 'NIFTY', underlying_exchange: null })).toEqual({
      symbol: '',
      exchange: '',
    })
  })
})
