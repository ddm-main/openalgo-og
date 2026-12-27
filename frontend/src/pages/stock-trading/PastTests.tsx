import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { FlaskConical } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import {
  type PastTest,
  type SetupKind,
  setupsKey,
  TESTS_KEY,
  tradeSetupsApi,
} from '@/api/trade-setups'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { Loading, Problem, Section } from '@/components/stock-trading/Section'
import { PriceChecks } from '@/components/trade-setups/PriceChecks'
import { RuleComparison } from '@/components/trade-setups/RuleComparison'
import { FIELD } from '@/components/trade-setups/SettingField'
import { NewTest, RunningTest } from '@/components/trade-setups/TestForm'
import { resultsOf, SetupComparison, SetupDetail } from '@/components/trade-setups/TestResults'
import { Button } from '@/components/ui/button'
import { EmptyState } from '@/components/ui/empty-state'
import { NativeSelect } from '@/components/ui/native-select'
import { PageHeader } from '@/components/ui/page-header'
import { Segmented } from '@/components/ui/segmented'
import { INSET, RULE_LINE } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { showToast } from '@/utils/toast'

const TITLE = 'Past tests'
const RUNNING_MS = 3_000

const when = new Intl.DateTimeFormat('en-IN', {
  day: 'numeric',
  month: 'short',
  hour: 'numeric',
  minute: '2-digit',
  timeZone: 'Asia/Kolkata',
})

const STATUS: Record<PastTest['status'], string> = {
  running: 'Running',
  done: 'Done',
  failed: 'Did not finish',
  stopped: 'Stopped',
}

function nameOf(test: PastTest): string {
  const names = test.request.setups.map((setup) => setup.name).join(', ')
  const what = test.request.compare ? `every entry rule for ${names}` : names
  return `${when.format(new Date(test.started_at))}: ${what}, ${test.request.days} days (${STATUS[test.status]})`
}

/** A finished test's results. */
function FinishedTest({ test }: { test: PastTest }) {
  const queryClient = useQueryClient()
  const [shown, setShown] = useState(0)
  const query = useQuery({
    queryKey: [...TESTS_KEY, test.id],
    queryFn: () => tradeSetupsApi.test(test.id),
    staleTime: Number.POSITIVE_INFINITY,
  })
  const remove = useMutation({
    mutationFn: () => tradeSetupsApi.removeTest(test.id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: TESTS_KEY }),
    onError: (error) =>
      showToast.error(wordsOf(error, 'The test could not be deleted. Try again.')),
  })
  const result = query.data?.result
  const detail = result
    ? `${result.days} trading days${test.request.kind === 'option' ? '' : `, ${result.stocks} different stocks listed`}. A past result does not promise a future one.`
    : undefined
  const results = result ? resultsOf(result) : []
  const setup = results[shown] ?? results[0]
  return (
    <>
      <Section
        title="Results"
        detail={detail}
        actions={
          <Button
            variant="outline"
            className={BAND_BUTTON}
            disabled={remove.isPending}
            onClick={() => remove.mutate()}
          >
            Delete test
          </Button>
        }
      >
        {test.problem ? <Problem>{test.problem}</Problem> : null}
        {query.isError ? (
          <Problem>
            {wordsOf(query.error, 'The results could not be loaded. Reload the page.')}
          </Problem>
        ) : null}
        {query.isPending ? <Loading>Loading the results</Loading> : null}
        {results.length > 0 ? <SetupComparison results={results} /> : null}
      </Section>
      {result?.compared ? (
        <RuleComparison
          compared={result.compared}
          kind={test.request.kind ?? 'stock'}
          setupName={test.request.setups[0].name}
        />
      ) : null}
      {result ? <PriceChecks result={result} kind={test.request.kind} /> : null}
      {setup ? (
        <>
          {results.length > 1 ? (
            <div className={cn('py-3', INSET)}>
              <Segmented
                aria-label="Setup to look at"
                className="inline-flex max-w-full overflow-x-auto"
                value={String(shown)}
                options={results.map((item, index) => ({
                  value: String(index),
                  label: item.name,
                }))}
                onValueChange={(value) => setShown(Number(value))}
              />
            </div>
          ) : null}
          <SetupDetail result={setup} />
        </>
      ) : null}
    </>
  )
}

/** Stocks and options have a page each; a page shows its own section's tests. */
export default function PastTests({ section = 'stock' }: { section?: 'stock' | 'option' }) {
  const [chosenId, setChosenId] = useState<number | null>(null)
  const [kind, setKind] = useState<SetupKind>(section)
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
  const own = tests.data.tests.filter(
    (test) => (test.request.kind === 'option') === (section === 'option')
  )
  const running = tests.data.tests.find((test) => test.status === 'running')
  // Replays have a page of their own.
  const list = own.filter((test) => !test.request.replay)
  const ended = list.filter((test) => test.status !== 'running')
  const chosen = ended.find((test) => test.id === chosenId) ?? (running ? undefined : ended[0])
  return (
    <div data-page-flush className="flex min-w-0 flex-col">
      <PageHeader
        title={TITLE}
        description="How your setups would have done on past days. No orders are placed from here."
      />
      <div className={cn('flex flex-wrap items-center gap-2 border-b py-3', RULE_LINE, INSET)}>
        {ended.length > 0 ? (
          <NativeSelect
            aria-label="Test to look at"
            className={cn(FIELD, 'w-auto max-w-full')}
            value={chosen?.id ?? ''}
            onChange={(event) => setChosenId(Number(event.target.value))}
          >
            {chosen ? null : <option value="">Choose an earlier test</option>}
            {ended.map((test) => (
              <option key={test.id} value={test.id}>
                {nameOf(test)}
              </option>
            ))}
          </NativeSelect>
        ) : null}
        <Button asChild variant="outline" className={BAND_BUTTON}>
          <Link to={`/${section}-trading/setups`}>Change setups</Link>
        </Button>
      </div>
      <NewTest
        // The other kind starts a form of its own, once its setups are here.
        key={setups.data.setups[0].id}
        kind={kind}
        onKind={section === 'option' ? undefined : setKind}
        setups={setups.data.setups}
        limits={tests.data}
        running={running !== undefined}
        onStarted={setChosenId}
      />
      {running ? (
        <RunningTest
          test={running}
          title={running.request.replay ? 'A day replay is being prepared' : 'Test running'}
        />
      ) : null}
      {chosen ? <FinishedTest key={chosen.id} test={chosen} /> : null}
      {list.length === 0 ? <EmptyState icon={FlaskConical} title="No past tests yet" /> : null}
    </div>
  )
}
