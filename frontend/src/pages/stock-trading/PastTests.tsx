import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { FlaskConical } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import {
  type PastTest,
  type SavedSetup,
  type SetupKind,
  setupsKey,
  TESTS_KEY,
  type TestList,
  tradeSetupsApi,
} from '@/api/trade-setups'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { Loading, Problem, Section } from '@/components/stock-trading/Section'
import { PriceChecks } from '@/components/trade-setups/PriceChecks'
import { FIELD } from '@/components/trade-setups/SettingField'
import { resultsOf, SetupComparison, SetupDetail } from '@/components/trade-setups/TestResults'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { EmptyState } from '@/components/ui/empty-state'
import { Input } from '@/components/ui/input'
import { NativeSelect } from '@/components/ui/native-select'
import { PageHeader } from '@/components/ui/page-header'
import { Progress } from '@/components/ui/progress'
import { Segmented } from '@/components/ui/segmented'
import { INSET, MICRO, RULE_LINE } from '@/lib/classes'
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
  return `${when.format(new Date(test.started_at))}: ${names}, ${test.request.days} days (${STATUS[test.status]})`
}

const numberFrom = (text: string): number => (text.trim() === '' ? Number.NaN : Number(text))

function NewTest({
  kind,
  setups,
  limits,
  running,
  onKind,
  onStarted,
}: {
  kind: SetupKind
  setups: SavedSetup[]
  limits: TestList
  running: boolean
  onKind: (kind: SetupKind) => void
  onStarted: (id: number) => void
}) {
  const queryClient = useQueryClient()
  const [chosen, setChosen] = useState<number[]>(() =>
    setups.slice(0, limits.most_setups).map((setup) => setup.id)
  )
  const [days, setDays] = useState(kind === 'swing' ? '250' : '10')
  const [source, setSource] = useState('own')
  const mostDays = kind === 'swing' ? limits.most_swing_days : limits.most_days
  const [symbols, setSymbols] = useState('')
  const [worse, setWorse] = useState('0.05')

  const start = useMutation({
    mutationFn: async () => {
      const names = source === 'own' ? [] : symbols.split(/[\s,]+/).filter(Boolean)
      if (source !== 'own' && names.length === 0) throw new Error('Type at least one stock.')
      return tradeSetupsApi.startTest({
        setup_ids: chosen.filter((id) => setups.some((setup) => setup.id === id)),
        days: numberFrom(days),
        symbols: names,
        worse_pct: numberFrom(worse),
      })
    },
    onSuccess: async (id) => {
      onStarted(id)
      await queryClient.invalidateQueries({ queryKey: TESTS_KEY })
    },
    onError: (error) =>
      showToast.error(wordsOf(error, 'The test could not start. Try again in a minute.')),
  })

  return (
    <Section
      title="New test"
      detail="Trades each setup on past days with your charges, under the money, trade and loss limits on Run Setups, using only what was known at the time. The first test downloads past prices from your broker, about a second a stock, so it can take many minutes."
      actions={
        <Button
          className={BAND_BUTTON}
          disabled={running || start.isPending || chosen.length === 0}
          onClick={() => start.mutate()}
        >
          Start test
        </Button>
      }
    >
      <div className={cn('flex flex-wrap items-start gap-x-8 gap-y-4 py-3', INSET)}>
        <div className="flex flex-col gap-1">
          <span className={MICRO}>Kind of setup</span>
          <Segmented
            aria-label="Kind of setup"
            value={kind}
            options={[
              { value: 'stock', label: 'Intraday' },
              { value: 'swing', label: 'Swing' },
            ]}
            onValueChange={(value) => onKind(value === 'swing' ? 'swing' : 'stock')}
          />
        </div>
        <fieldset className="flex flex-col gap-2">
          <legend className={cn(MICRO, 'mb-1')}>Setups (up to {limits.most_setups})</legend>
          {setups.map((setup) => {
            const on = chosen.includes(setup.id)
            return (
              <label key={setup.id} className="flex items-center gap-2 text-sm">
                <Checkbox
                  checked={on}
                  disabled={!on && chosen.length >= limits.most_setups}
                  onCheckedChange={() =>
                    setChosen(on ? chosen.filter((id) => id !== setup.id) : [...chosen, setup.id])
                  }
                />
                {setup.name}
              </label>
            )
          })}
        </fieldset>
        <label className="flex flex-col gap-1">
          <span className={MICRO}>Trading days (up to {mostDays})</span>
          <Input
            type="number"
            min={1}
            max={mostDays}
            className={cn(FIELD, 'w-32 font-mono')}
            value={days}
            onChange={(event) => setDays(event.target.value)}
          />
        </label>
        <div className="flex flex-col gap-1">
          <span className={MICRO}>Stocks</span>
          <Segmented
            aria-label="Stocks"
            value={source}
            options={[
              { value: 'own', label: "Each setup's own stocks" },
              { value: 'chosen', label: 'Stocks I choose' },
            ]}
            onValueChange={setSource}
          />
          {source === 'chosen' ? (
            <Input
              aria-label="Stocks to test"
              placeholder="RELIANCE, SBIN"
              className={cn(FIELD, 'mt-1 w-80 max-w-full')}
              value={symbols}
              onChange={(event) => setSymbols(event.target.value)}
            />
          ) : null}
        </div>
        <label className="flex flex-col gap-1">
          <span className={MICRO}>Worse price on each order (%)</span>
          <Input
            type="number"
            min={0}
            max={5}
            step="any"
            className={cn(FIELD, 'w-32 font-mono')}
            value={worse}
            onChange={(event) => setWorse(event.target.value)}
          />
        </label>
      </div>
    </Section>
  )
}

function RunningTest({ test }: { test: PastTest }) {
  const queryClient = useQueryClient()
  const stop = useMutation({
    mutationFn: () => tradeSetupsApi.stopTest(test.id),
    onSettled: () => queryClient.invalidateQueries({ queryKey: TESTS_KEY }),
    onError: (error) =>
      showToast.error(wordsOf(error, 'The test could not be stopped. Try again.')),
  })
  const counted = test.total > 0 ? ` ${test.done} of ${test.total} stocks.` : ''
  return (
    <Section
      title="Test running"
      detail={`${test.stage || 'Starting'}.${counted} You can leave this page.`}
      actions={
        <Button
          variant="outline"
          className={BAND_BUTTON}
          disabled={stop.isPending}
          onClick={() => stop.mutate()}
        >
          Stop test
        </Button>
      }
    >
      <div className={cn('py-3', INSET)}>
        <Progress
          aria-label="Test progress"
          tone="accent"
          value={test.total > 0 ? test.done : undefined}
          max={test.total || 100}
        />
      </div>
    </Section>
  )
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
    ? `${result.days} trading days, ${result.stocks} different stocks listed. A past result does not promise a future one.`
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
        {result ? <SetupComparison results={results} /> : null}
      </Section>
      {result ? <PriceChecks result={result} /> : null}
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

export default function PastTests() {
  const [chosenId, setChosenId] = useState<number | null>(null)
  const [kind, setKind] = useState<SetupKind>('stock')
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
  const list = tests.data.tests
  const running = list.find((test) => test.status === 'running')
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
          <Link to="/stock-trading/setups">Change setups</Link>
        </Button>
      </div>
      <NewTest
        // The other kind starts a form of its own, once its setups are here.
        key={setups.data.setups[0].id}
        kind={kind}
        onKind={setKind}
        setups={setups.data.setups}
        limits={tests.data}
        running={running !== undefined}
        onStarted={setChosenId}
      />
      {running ? <RunningTest test={running} /> : null}
      {chosen ? <FinishedTest key={chosen.id} test={chosen} /> : null}
      {list.length === 0 ? <EmptyState icon={FlaskConical} title="No past tests yet" /> : null}
    </div>
  )
}
