import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { FlaskConical, Plus } from 'lucide-react'
import { useState } from 'react'
import { useSearchParams } from 'react-router'
import { type SetupKind, setupsKey, TESTS_KEY, tradeSetupsApi } from '@/api/trade-setups'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { Loading, Problem } from '@/components/stock-trading/Section'
import { FinishedTest } from '@/components/trade-setups/FinishedTest'
import { NewTest, RunningTest } from '@/components/trade-setups/TestForm'
import { TestTable } from '@/components/trade-setups/TestTable'
import { Button } from '@/components/ui/button'
import { EmptyState } from '@/components/ui/empty-state'
import { PageHeader } from '@/components/ui/page-header'
import { wordsOf } from '@/lib/errorWords'

const TITLE = 'Past tests'
const RUNNING_MS = 3_000

/** The strategy or the test a link asks for, or null. */
function idIn(params: URLSearchParams, name: string): number | null {
  const id = Number(params.get(name))
  return Number.isInteger(id) && id > 0 ? id : null
}

/** Stocks and options have a page each; a page shows its own section's tests. */
export default function PastTests({ section = 'stock' }: { section?: 'stock' | 'option' }) {
  const [params, setParams] = useSearchParams()
  const [kind, setKind] = useState<SetupKind>(
    section === 'stock' && params.get('kind') === 'swing' ? 'swing' : section
  )
  const asked = idIn(params, 'new')
  const [adding, setAdding] = useState(asked !== null)
  const setups = useQuery({
    queryKey: setupsKey(kind),
    queryFn: () => tradeSetupsApi.setups(kind),
    // The page stays as it is while the other kind loads.
    placeholderData: keepPreviousData,
  })
  const tests = useQuery({
    queryKey: TESTS_KEY,
    queryFn: tradeSetupsApi.tests,
    refetchInterval: ({ state }) =>
      state.data?.tests.some((test) => test.status === 'running') ? RUNNING_MS : false,
  })

  if (!setups.data || !tests.data) {
    const error = setups.error ?? tests.error
    return (
      <div data-page-flush>
        <PageHeader title={TITLE} />
        {error ? (
          <Problem>{wordsOf(error, 'Past tests could not be loaded. Reload the page.')}</Problem>
        ) : (
          <Loading>Loading your tests</Loading>
        )}
      </div>
    )
  }
  const running = tests.data.tests.find((test) => test.status === 'running')
  const ended = tests.data.tests.filter(
    ({ request, status }) =>
      (request.kind === 'option') === (section === 'option') &&
      // Replays have a page of their own.
      !request.replay &&
      status !== 'running'
  )
  const chosen = ended.find((test) => test.id === idIn(params, 'test')) ?? ended[0]
  const choose = (id: number) => setParams({ test: String(id) }, { replace: true })
  return (
    <div data-page-flush className="flex min-w-0 flex-col">
      <PageHeader
        title={TITLE}
        actions={
          <Button className={BAND_BUTTON} onClick={() => setAdding(true)}>
            <Plus aria-hidden />
            New test
          </Button>
        }
      />
      {adding ? (
        <NewTest
          // The other kind starts a form of its own, once its strategies are here.
          key={setups.data.setups[0].id}
          kind={kind}
          only={asked}
          onKind={section === 'option' ? undefined : setKind}
          setups={setups.data.setups}
          limits={tests.data}
          running={running !== undefined}
          onStarted={choose}
          onClose={() => setAdding(false)}
        />
      ) : null}
      {running ? (
        <RunningTest
          test={running}
          title={running.request.replay ? 'A day replay is being prepared' : 'Test running'}
        />
      ) : null}
      {ended.length > 0 ? (
        <TestTable tests={ended} chosenId={chosen.id} onChoose={choose} />
      ) : running ? null : (
        <EmptyState
          icon={FlaskConical}
          title="No past tests yet"
          description="Test a strategy on past days to see how often it wins and what it makes after charges."
        />
      )}
      {chosen ? <FinishedTest key={chosen.id} test={chosen} /> : null}
    </div>
  )
}
