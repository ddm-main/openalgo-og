import { useQuery } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { Link, useNavigate } from 'react-router'
import { type SavedSetup, type SetupKind, TESTS_KEY, tradeSetupsApi } from '@/api/trade-setups'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { Loading, Problem, Section } from '@/components/stock-trading/Section'
import { Button } from '@/components/ui/button'
import { INSET } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { testsPath } from './strategyHold'
import { TestTable } from './TestTable'

/** The finished past tests that traded one strategy. */
export function StrategyTests({ setup, kind }: { setup: SavedSetup; kind: SetupKind }) {
  const navigate = useNavigate()
  const query = useQuery({ queryKey: TESTS_KEY, queryFn: tradeSetupsApi.tests })
  if (!query.data) {
    return query.isError ? (
      <Problem>{wordsOf(query.error, 'The tests could not be loaded. Reload the page.')}</Problem>
    ) : (
      <Loading>Loading the tests</Loading>
    )
  }
  const own = query.data.tests.filter(
    ({ request, status }) =>
      status === 'done' &&
      !request.replay &&
      (request.kind ?? 'stock') === kind &&
      request.setups.some(({ name }) => name === setup.name)
  )
  const path = testsPath(kind)
  return (
    <Section
      title="Past tests"
      detail="How it would have done on past days, at real prices."
      actions={
        <Button asChild variant="outline" className={BAND_BUTTON}>
          <Link to={`${path}?new=${setup.id}&kind=${kind}`}>
            <Plus aria-hidden />
            Test it
          </Link>
        </Button>
      }
    >
      {own.length > 0 ? (
        <TestTable tests={own} chosenId={null} onChoose={(id) => navigate(`${path}?test=${id}`)} />
      ) : (
        <p className={cn('text-text-2 py-3 text-sm', INSET)}>Not tested yet.</p>
      )}
    </Section>
  )
}
