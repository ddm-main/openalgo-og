import { useQueries, useQuery } from '@tanstack/react-query'
import { ArrowLeft, FlaskConical, Plus } from 'lucide-react'
import { useState } from 'react'
import { useSearchParams } from 'react-router'
import { type SetupKind, setupsKey, TESTS_KEY, tradeSetupsApi } from '@/api/trade-setups'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { spanText } from '@/components/stock-trading/dates'
import { STOCK_KINDS } from '@/components/stock-trading/holds'
import { Loading, Problem } from '@/components/stock-trading/Section'
import { StockSettings } from '@/components/stock-trading/StockSettings'
import { FinishedTest } from '@/components/trade-setups/FinishedTest'
import { PlayedDay } from '@/components/trade-setups/PlayedDay'
import { groupOf, type Shown, TestFilter } from '@/components/trade-setups/TestFilter'
import { NewTest, RunningTest } from '@/components/trade-setups/TestForm'
import { namesOf, TestTable } from '@/components/trade-setups/TestTable'
import { Button } from '@/components/ui/button'
import { EmptyState } from '@/components/ui/empty-state'
import { INSET, RULE_LINE } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'

const RUNNING_MS = 3_000
const KINDS: Record<'stock' | 'option', SetupKind[]> = { stock: STOCK_KINDS, option: ['option'] }

/** The strategy or the test a link asks for, or null. */
function idIn(params: URLSearchParams, name: string): number | null {
  const id = Number(params.get(name))
  return Number.isInteger(id) && id > 0 ? id : null
}

/** Strategies tested on past days: every test, one test opened, or a day of it played. */
export default function Tests({ section }: { section: 'stock' | 'option' }) {
  const kinds = KINDS[section]
  // In the address: `test` is the one opened, `play` a replay started from it.
  const [params, setParams] = useSearchParams()
  const asked = idIn(params, 'new')
  const [adding, setAdding] = useState(asked !== null)
  const [shown, setShown] = useState<Shown>('done')
  const saved = useQueries({
    queries: kinds.map((kind) => ({
      queryKey: setupsKey(kind),
      queryFn: () => tradeSetupsApi.setups(kind),
    })),
  })
  const list = useQuery({
    queryKey: TESTS_KEY,
    queryFn: tradeSetupsApi.tests,
    refetchInterval: ({ state }) =>
      state.data?.tests.some((test) => test.status === 'running') ? RUNNING_MS : false,
  })

  if (!list.data || saved.some(({ data }) => !data)) {
    const error = list.error ?? saved.find((each) => each.error)?.error
    return (
      <div data-page-flush>
        <h1 className="sr-only">Tests</h1>
        {error ? (
          <Problem>{wordsOf(error, 'Past tests could not be loaded. Reload the page.')}</Problem>
        ) : (
          <Loading>Loading your tests</Loading>
        )}
      </div>
    )
  }
  const strategies = saved.flatMap(({ data }, at) =>
    data
      ? data.setups
          .filter((setup) => !setup.hidden || setup.id === asked)
          .map((setup) => ({ kind: kinds[at], setup }))
      : []
  )
  const running = list.data.tests.find((test) => test.status === 'running')
  const own = list.data.tests.filter(
    ({ request }) => (request.kind === 'option') === (section === 'option')
  )
  const ended = own.filter((test) => test.status !== 'running')
  const testId = idIn(params, 'test')
  const opened = own.find((test) => test.id === (idIn(params, 'play') ?? testId))
  const open = (id: number) => setParams({ test: String(id) })
  const back = (
    <Button
      variant="outline"
      className={BAND_BUTTON}
      aria-label={params.has('play') ? 'Back to the test' : 'All tests'}
      onClick={() => setParams(params.has('play') && testId ? { test: String(testId) } : {})}
    >
      <ArrowLeft aria-hidden />
    </Button>
  )
  const band = cn('flex flex-wrap items-center gap-2 border-b py-3', RULE_LINE, INSET)
  const progress = running ? (
    <RunningTest
      test={running}
      title={running.request.replay ? 'Getting the day ready' : 'Test running'}
    />
  ) : null
  if (opened) {
    return (
      <div data-page-flush className="flex min-w-0 flex-col">
        {opened.status === 'running' ? (
          <>
            <h1 className="sr-only">Tests</h1>
            <div className={band}>{back}</div>
            {progress}
          </>
        ) : opened.request.replay ? (
          <PlayedDay key={opened.id} test={opened}>
            {back}
            <h1 className="text-sm font-semibold">
              {opened.summary ? `${spanText(opened.summary.from, opened.summary.to)}: ` : null}
              {namesOf(opened)}
            </h1>
          </PlayedDay>
        ) : (
          <FinishedTest
            key={opened.id}
            test={opened}
            onPlayed={(id) => setParams({ test: String(opened.id), play: String(id) })}
          >
            {back}
          </FinishedTest>
        )}
      </div>
    )
  }
  return (
    <div data-page-flush className="flex min-w-0 flex-col">
      {/* The top bar shows the page's name; this is its heading for a screen reader. */}
      <h1 className="sr-only">Tests</h1>
      <div className={band}>
        {ended.length > 0 ? <TestFilter tests={ended} shown={shown} onShown={setShown} /> : null}
        <div className="ml-auto flex gap-2">
          {section === 'stock' ? <StockSettings /> : null}
          <Button className={BAND_BUTTON} onClick={() => setAdding(true)}>
            <Plus aria-hidden />
            New test
          </Button>
        </div>
      </div>
      {adding ? (
        <NewTest
          strategies={strategies}
          only={asked}
          limits={list.data}
          running={running !== undefined}
          onStarted={open}
          onClose={() => setAdding(false)}
        />
      ) : null}
      {progress}
      {ended.length > 0 ? (
        <TestTable tests={ended.filter((test) => groupOf(test) === shown)} onChoose={open} />
      ) : running ? null : (
        <EmptyState
          icon={FlaskConical}
          title="No past tests yet"
          description="Test a strategy on past days to see how often it wins and what it makes after charges."
        />
      )}
    </div>
  )
}
