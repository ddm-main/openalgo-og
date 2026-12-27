import { describe, expect, it } from 'vitest'
import { dayText, fullDayText, monthText, shiftMonth, shortDayText, weeksOf } from './dates'

describe('calendar dates', () => {
  it('starts each week on Monday and leaves other months out', () => {
    const weeks = weeksOf('2026-12')
    expect(weeks).toHaveLength(5)
    expect(weeks[0]).toEqual([
      null,
      '2026-12-01',
      '2026-12-02',
      '2026-12-03',
      '2026-12-04',
      '2026-12-05',
      '2026-12-06',
    ])
    expect(weeks[4]).toEqual([
      '2026-12-28',
      '2026-12-29',
      '2026-12-30',
      '2026-12-31',
      null,
      null,
      null,
    ])
  })

  it('knows the length of a month in a leap year and in an ordinary one', () => {
    expect(weeksOf('2028-02').flat().filter(Boolean)).toHaveLength(29)
    expect(weeksOf('2027-02').flat().filter(Boolean)).toHaveLength(28)
    // February 2027 starts on a Monday, so it fills four weeks exactly.
    expect(weeksOf('2027-02')).toHaveLength(4)
  })

  it('moves across a year end', () => {
    expect(shiftMonth('2026-12', 1)).toBe('2027-01')
    expect(shiftMonth('2026-01', -1)).toBe('2025-12')
  })

  it('writes a date the same wherever the computer is', () => {
    expect(dayText('2026-12-24')).toBe('Thu, 24 Dec, 2026')
    expect(fullDayText('2026-12-24')).toBe('24 December 2026')
    expect(shortDayText('2026-12-24')).toBe('24 Dec')
    expect(monthText('2026-12')).toBe('December 2026')
  })
})
