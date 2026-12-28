import { useQueries, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { DESK_KEY, type DeskTrade, type TradeMode, tradeDeskApi } from '@/api/trade-desk'
import {
  type SetupKind,
  TESTED_DAY_KEY,
  type TestedDay,
  type TestTrade,
  tradeSetupsApi,
} from '@/api/trade-setups'

/** Today is looked at once a minute; a day that is over does not change by itself. */
const TODAY_MS = 60_000

export type Source = TradeMode | 'test'
const SOURCES: { value: Source; label: string }[] = [
  { value: 'live', label: 'Live' },
  { value: 'sandbox', label: 'Sandbox' },
  { value: 'test', label: 'Past test' },
]

/** One trade as a day adds them up, wherever it was made. */
export interface Counted {
  symbol: string
  net: number
}

/** What was traded on a day: in Live, in Sandbox, and by past tests. */
export interface DayTraded {
  desk: DeskTrade[]
  tests: TestedDay[]
  /** Where there were trades or tests, the real ones first. */
  sources: { value: Source; label: string }[]
  source: Source
  choose: (source: Source) => void
  /** The chosen source's trades. */
  own: DeskTrade[]
  tested: TestTrade[]
  counted: Counted[]
}

export function useDayTrades(
  kinds: SetupKind[],
  date: string,
  isToday: boolean
): { traded: DayTraded | null; error: unknown } {
  const [asked, choose] = useState<Source | null>(null)
  const desk = useQuery({
    queryKey: [...DESK_KEY, 'day', ...kinds, date],
    queryFn: () => tradeDeskApi.day(kinds, date),
    refetchInterval: isToday ? TODAY_MS : false,
  })
  const tests = useQueries({
    queries: kinds.map((kind) => ({
      queryKey: [...TESTED_DAY_KEY, kind, date],
      queryFn: () => tradeSetupsApi.testedDay(kind, date),
      enabled: !isToday,
    })),
    combine: (results) => ({
      data: results.every((result) => result.data)
        ? results.flatMap((result) => result.data ?? [])
        : undefined,
      error: results.find((result) => result.error)?.error ?? null,
    }),
  })
  if (!desk.data || (!isToday && !tests.data)) {
    return { traded: null, error: desk.error ?? tests.error }
  }
  const found = desk.data
  const days = tests.data ?? []
  const sources = SOURCES.filter(({ value }) =>
    value === 'test' ? days.length > 0 : found.some((trade) => trade.mode === value)
  )
  const source = sources.find(({ value }) => value === asked)?.value ?? sources[0]?.value
  const own = found.filter((trade) => trade.mode === source)
  const tested =
    source === 'test'
      ? days.flatMap((each) => each.trades.map((trade) => ({ ...trade, setup: each.setup })))
      : []
  return {
    traded: {
      desk: found,
      tests: days,
      sources,
      source: source ?? 'sandbox',
      choose,
      own,
      tested,
      counted: [
        ...own.map((trade) => ({ symbol: trade.symbol, net: trade.money })),
        ...tested.map(({ symbol, net }) => ({ symbol, net })),
      ],
    },
    error: null,
  }
}
