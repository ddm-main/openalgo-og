import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import {
  type SavedSetup,
  type SetupConfig,
  type SetupKind,
  type SetupRecord,
  TODAY_KEY,
  tradeSetupsApi,
} from '@/api/trade-setups'
import { shortDayText } from '@/components/stock-trading/dates'
import { FigureBand, Money, Won } from '@/components/stock-trading/FigureBand'
import { Loading, Problem } from '@/components/stock-trading/Section'
import { MISSING } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { Improvements } from './Improvements'
import { OwnTrades } from './OwnTrades'

/** Everything one strategy has made so far, in each place. */
function SoFar({ record, base }: { record: SetupRecord; base: string }) {
  const { test } = record
  const place = (label: string, made: SetupRecord['sandbox']) => ({
    label,
    value: made ? <Money value={made.net} /> : MISSING,
    note: made ? <Won wins={made.wins} trades={made.trades} /> : 'No trades yet',
  })
  return (
    <FigureBand
      label="Made so far"
      figures={[
        place('Sandbox, all days', record.sandbox),
        place('Live, all days', record.live),
        {
          ...place('Newest past test', test),
          note: test ? (
            <Link
              className="underline underline-offset-2"
              to={`${base}/past-tests?test=${test.id}`}
            >
              {shortDayText(test.from)} to {shortDayText(test.to)}
              {test.changed ? ', before your changes' : null}
            </Link>
          ) : (
            'Not tested yet'
          ),
        },
      ]}
    />
  )
}

/** Why one strategy makes or loses money, and tested changes to it. */
export function ImproveStrategy({
  setup,
  kind,
  record,
  onUse,
}: {
  setup: SavedSetup
  kind: SetupKind
  record: SetupRecord | undefined
  onUse: (config: SetupConfig) => void
}) {
  const calendar = useQuery({
    queryKey: TODAY_KEY,
    queryFn: tradeSetupsApi.today,
  })
  if (!calendar.data) {
    return calendar.isError ? (
      <Problem>{wordsOf(calendar.error, 'This page could not be loaded. Reload it.')}</Problem>
    ) : (
      <Loading>Loading the strategy</Loading>
    )
  }
  return (
    <>
      {record ? (
        <SoFar record={record} base={kind === 'option' ? '/option-trading' : '/stock-trading'} />
      ) : null}
      <OwnTrades setup={setup} kind={kind} today={calendar.data.today} />
      <Improvements setup={setup} kind={kind} onUse={onUse} />
    </>
  )
}
