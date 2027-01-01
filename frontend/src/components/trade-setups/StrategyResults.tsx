import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import {
  type SavedSetup,
  type SetupKind,
  type SetupRecord,
  TODAY_KEY,
  tradeSetupsApi,
} from '@/api/trade-setups'
import { spanText } from '@/components/stock-trading/dates'
import { FigureBand, Money, Won } from '@/components/stock-trading/FigureBand'
import { Loading, Problem } from '@/components/stock-trading/Section'
import { MISSING } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { AiResults, EarlierRounds } from './AiResults'
import { OwnTrades } from './OwnTrades'
import { testsPath } from './strategyHold'

/** Everything one strategy has made so far, in each place. */
function SoFar({ record, kind }: { record: SetupRecord; kind: SetupKind }) {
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
              to={`${testsPath(kind)}?test=${test.id}`}
            >
              {spanText(test.from, test.to)}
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

/** What one strategy made, and why its trades went as they did. */
export function StrategyResults({
  setup,
  kind,
  record,
}: {
  setup: SavedSetup
  kind: SetupKind
  record: SetupRecord | undefined
}) {
  const calendar = useQuery({ queryKey: TODAY_KEY, queryFn: tradeSetupsApi.today })
  if (!calendar.data) {
    return calendar.isError ? (
      <Problem>
        {wordsOf(calendar.error, 'The results could not be loaded. Reload the page.')}
      </Problem>
    ) : (
      <Loading>Loading the results</Loading>
    )
  }
  return (
    <>
      {record ? <SoFar record={record} kind={kind} /> : null}
      <OwnTrades setup={setup} today={calendar.data.today} />
      <AiResults setupId={setup.id} />
      <EarlierRounds setupId={setup.id} />
    </>
  )
}
