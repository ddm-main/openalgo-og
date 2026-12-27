import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Rewind } from 'lucide-react'
import { type ReactNode, useState } from 'react'
import {
  type PastTest,
  type SetupKind,
  setupsKey,
  TESTS_KEY,
  tradeSetupsApi,
} from '@/api/trade-setups'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { DayPlayer } from '@/components/day-replay/DayPlayer'
import { shortDayText } from '@/components/stock-trading/dates'
import { Loading, Problem, Section } from '@/components/stock-trading/Section'
import { PriceChecks } from '@/components/trade-setups/PriceChecks'
import { FIELD } from '@/components/trade-setups/SettingField'
import { NewTest, RunningTest } from '@/components/trade-setups/TestForm'
import { resultsOf, SetupComparison } from '@/components/trade-setups/TestResults'
import { Button } from '@/components/ui/button'
import { EmptyState } from '@/components/ui/empty-state'
import { NativeSelect } from '@/components/ui/native-select'
import { PageHeader } from '@/components/ui/page-header'
import { Segmented } from '@/components/ui/segmented'
import { INSET, RULE_LINE } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { showToast } from '@/utils/toast'

const TITLE = 'Day replay'
const RUNNING_MS = 3_000

const when = new Intl.DateTimeFormat('en-IN', {
  day: 'numeric',
  month: 'short',
  hour: 'numeric',
  minute: '2-digit',
  timeZone: 'Asia/Kolkata',
})
const ENDED: Partial<Record<PastTest['status'], string>> = {
  failed: ' (did not finish)',
  stopped: ' (stopped)',
}

function nameOf(test: PastTest): string {
  const names = test.request.setups.map((setup) => setup.name).join(', ')
  const { summary } = test
  const days = !summary
    ? when.format(new Date(test.started_at))
    : summary.from === summary.to
      ? shortDayText(summary.from)
      : `${shortDayText(summary.from)} to ${shortDayText(summary.to)}`
  return `${days}: ${names}${ENDED[test.status] ?? ''}`
}

/** One replay. `children` choose which, at the start of its band. */
function Replay({ test, children }: { test: PastTest; children: ReactNode }) {
  const queryClient = useQueryClient()
  const [shown, setShown] = useState<number | null>(null)
  const [day, setDay] = useState<string | null>(null)
  const query = useQuery({
    queryKey: [...TESTS_KEY, test.id],
    queryFn: () => tradeSetupsApi.test(test.id),
    staleTime: Number.POSITIVE_INFINITY,
  })
  const remove = useMutation({
    mutationFn: () => tradeSetupsApi.removeTest(test.id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: TESTS_KEY }),
    onError: (error) =>
      showToast.error(wordsOf(error, 'The replay could not be deleted. Try again.')),
  })
  const result = query.data?.result
  const results = result ? resultsOf(result) : []
  // Several strategies are played together first, because that is how they would run.
  const at = shown ?? results.length - 1
  const setup = results[at]
  const days = setup?.replay?.map((told) => told.date) ?? []
  const chosen = day !== null && days.includes(day) ? day : days[0]
  const byDay = test.request.kind === 'swing'
  return (
    <>
      <div className={cn('flex flex-wrap items-center gap-3 border-b py-3', RULE_LINE, INSET)}>
        {children}
        {setup && results.length > 1 ? (
          <Segmented
            aria-label="Strategy to play"
            className="inline-flex max-w-full overflow-x-auto"
            value={String(at)}
            options={results.map((item, index) => ({ value: String(index), label: item.name }))}
            onValueChange={(value) => setShown(Number(value))}
          />
        ) : null}
        {setup && chosen && !byDay && days.length > 1 ? (
          <Segmented
            aria-label="Day to play"
            className="inline-flex max-w-full overflow-x-auto"
            value={chosen}
            options={days.map((date) => ({ value: date, label: shortDayText(date) }))}
            onValueChange={setDay}
          />
        ) : null}
        <Button
          variant="outline"
          className={cn(BAND_BUTTON, 'ml-auto')}
          disabled={remove.isPending}
          onClick={() => remove.mutate()}
        >
          Delete replay
        </Button>
      </div>
      {test.problem ? <Problem>{test.problem}</Problem> : null}
      {query.isError ? (
        <Problem>
          {wordsOf(query.error, 'The replay could not be loaded. Reload the page.')}
        </Problem>
      ) : null}
      {query.isPending ? <Loading>Loading the replay</Loading> : null}
      {result?.account && setup && chosen ? (
        <DayPlayer
          // Another day or strategy starts at the opening again.
          key={`${test.id}-${at}-${chosen}`}
          testId={test.id}
          line={{ days: byDay ? days : [chosen], byDay }}
          result={setup}
          limits={result.account}
        />
      ) : null}
      {result ? (
        <>
          <Section title="How it ended" detail="Every day of this replay, to its close.">
            <SetupComparison results={results} />
          </Section>
          <PriceChecks result={result} kind={test.request.kind} />
        </>
      ) : null}
    </>
  )
}

/** Stocks and options have a page each; a page shows its own section's tests. */
export default function DayReplay({ section = 'stock' }: { section?: 'stock' | 'option' }) {
  const [chosenId, setChosenId] = useState<number | null>(null)
  const [adding, setAdding] = useState(false)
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
  const error = setups.error ?? tests.error
  if (!setups.data || !tests.data) {
    return (
      <div data-page-flush>
        <PageHeader title={TITLE} />
        {error ? (
          <Problem>{wordsOf(error, 'Replays could not be loaded. Reload the page.')}</Problem>
        ) : (
          <Loading>Loading your replays</Loading>
        )}
      </div>
    )
  }
  const own = tests.data.tests.filter(
    (test) => (test.request.kind === 'option') === (section === 'option')
  )
  const running = tests.data.tests.find((test) => test.status === 'running')
  const ended = own.filter((test) => test.request.replay && test.status !== 'running')
  const chosen = ended.find((test) => test.id === chosenId) ?? (running ? undefined : ended[0])
  const picker = (
    <NativeSelect
      aria-label="Replay to look at"
      className={cn(FIELD, 'w-auto max-w-full')}
      value={chosen?.id ?? ''}
      onChange={(event) => setChosenId(Number(event.target.value))}
    >
      {chosen ? null : <option value="">Choose an earlier replay</option>}
      {ended.map((test) => (
        <option key={test.id} value={test.id}>
          {nameOf(test)}
        </option>
      ))}
    </NativeSelect>
  )
  return (
    <div data-page-flush className="flex min-w-0 flex-col">
      <PageHeader
        title={TITLE}
        actions={
          <Button className={BAND_BUTTON} onClick={() => setAdding(true)}>
            <Plus aria-hidden />
            New replay
          </Button>
        }
      />
      {adding ? (
        <NewTest
          // The other kind starts a form of its own, once its strategies are here.
          key={setups.data.setups[0].id}
          replay
          kind={kind}
          onKind={section === 'option' ? undefined : setKind}
          setups={setups.data.setups}
          limits={tests.data}
          running={running !== undefined}
          onStarted={setChosenId}
          onClose={() => setAdding(false)}
        />
      ) : null}
      {running ? (
        <RunningTest
          test={running}
          title={running.request.replay ? 'Getting the replay ready' : 'A past test is running'}
        />
      ) : null}
      {chosen ? (
        <Replay key={chosen.id} test={chosen}>
          {picker}
        </Replay>
      ) : ended.length > 0 ? (
        <div className={cn('border-b py-3', RULE_LINE, INSET)}>{picker}</div>
      ) : running ? null : (
        <EmptyState
          icon={Rewind}
          title="No replays yet"
          description="Play a past day back as if it were live, on real prices, and watch each trade open and close."
        />
      )}
    </div>
  )
}
