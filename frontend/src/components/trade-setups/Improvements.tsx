import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import {
  type Improved,
  type PastTest,
  type SavedSetup,
  type SetupConfig,
  type SetupKind,
  type StudiedTrade,
  TESTS_KEY,
  type TestResult,
  type TriedChange,
  tradeSetupsApi,
} from '@/api/trade-setups'
import { BAND_BUTTON, BOOK_TABLE } from '@/components/books-a/bookStyles'
import { shortDayText } from '@/components/stock-trading/dates'
import { Money } from '@/components/stock-trading/FigureBand'
import { Loading, Problem, Section } from '@/components/stock-trading/Section'
import { Button } from '@/components/ui/button'
import { Segmented } from '@/components/ui/segmented'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { INSET, MISSING, RULE_LINE } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { showToast } from '@/utils/toast'
import { verdictOn } from './lessonWords'
import { LessonTable, StudiedTrades } from './StudiedTrades'
import { isChanged } from './setupDraft'
import { RunningTest } from './TestForm'

const RUNNING_MS = 3_000
/** Trading days to learn from. An option's prices are kept only since the last expiry. */
const SPANS: Record<SetupKind, string[]> = {
  stock: ['10', '20', '30'],
  swing: ['120', '250'],
  option: ['3', '5'],
}
/** What past prices leave out of a fill, in percent of the price. */
const WORSE_PCT: Record<SetupKind, number> = { stock: 0.05, swing: 0.05, option: 0.5 }

function found({ own, tried }: Improved): string {
  const better = tried.filter((change) => change.better)
  if (own.all.trades === 0)
    return 'It took no trade in these days, so there is nothing to learn yet.'
  if (tried.length === 0) return 'Its trades did not point to any one change.'
  if (better.length === 0) {
    return 'No change did better in both the earlier and the latest days, so keep the strategy as it is.'
  }
  const safe = better.filter((change) => change.doubts.length === 0).length
  return safe > 0
    ? `${safe} of ${tried.length} changes did better and passed every check. Run it in Sandbox first.`
    : `${better.length} of ${tried.length} changes did better than now, but none passed every check. Use one in Sandbox only.`
}

function Row({
  change,
  own,
  onUse,
}: {
  change: TriedChange
  own: TriedChange
  /** Missing when the change cannot be used. */
  onUse?: (config: SetupConfig) => void
}) {
  const part = (totals: TriedChange['earlier']) => (totals ? <Money value={totals.net} /> : MISSING)
  return (
    <TableRow>
      <TableCell className="min-w-64 font-medium whitespace-normal">
        {change.own ? 'Your strategy now' : change.name}
        {change.because ? (
          <span className="text-text-2 block text-xs font-normal">{change.because}</span>
        ) : null}
      </TableCell>
      <TableCell className="min-w-52 whitespace-normal">
        {change.own ? MISSING : verdictOn(change, own)}
      </TableCell>
      <TableCell className="text-right font-mono">
        <Money value={change.all.net} />
      </TableCell>
      <TableCell className="text-right font-mono">{part(change.earlier)}</TableCell>
      <TableCell className="text-right font-mono">{part(change.latest)}</TableCell>
      <TableCell className="text-right font-mono">
        {change.all.trades}
        <span className="text-text-2 block text-xs">{change.all.wins} won</span>
      </TableCell>
      <TableCell>
        {change.better && onUse ? (
          <Button
            variant="outline"
            size="sm"
            aria-label={`Use this change: ${change.name}`}
            onClick={() => onUse(change.config)}
          >
            Use this change
          </Button>
        ) : null}
      </TableCell>
    </TableRow>
  )
}

function Result({
  result,
  improved,
  setup,
  onUse,
}: {
  result: TestResult
  improved: Improved
  setup: SavedSetup
  onUse: (config: SetupConfig) => void
}) {
  const [showTrades, setShowTrades] = useState(false)
  const { own, tried, untried, lessons } = improved
  // A change is made to the settings that were tested, so newer ones would be lost with it.
  const outdated = isChanged(setup, { name: setup.name, config: own.config })
  const trades = result.setups[0].trades.filter((trade): trade is StudiedTrade => 'lesson' in trade)
  return (
    <>
      <p className={cn('border-b py-3 text-sm', RULE_LINE, INSET)}>
        {shortDayText(result.from)} to {shortDayText(result.to)}. {found(improved)}
      </p>
      {outdated ? (
        <p className={cn('text-warning border-b py-3 text-sm', RULE_LINE, INSET)}>
          You changed this strategy after this test. Find improvements again before using a change.
        </p>
      ) : null}
      <Table className={BOOK_TABLE} aria-label="Changes tried">
        <TableHeader>
          <TableRow>
            <TableHead>Change</TableHead>
            <TableHead>Result</TableHead>
            <TableHead className="text-right">Profit after charges</TableHead>
            <TableHead className="text-right">Earlier days</TableHead>
            <TableHead className="text-right">Latest days</TableHead>
            <TableHead className="text-right">Trades</TableHead>
            <TableHead>
              <span className="sr-only">Use</span>
            </TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {[own, ...tried].map((change) => (
            <Row key={change.rule} change={change} own={own} onUse={outdated ? undefined : onUse} />
          ))}
        </TableBody>
      </Table>
      {untried.length > 0 ? (
        <ul
          className={cn('text-text-2 flex flex-col gap-1 border-b py-3 text-sm', RULE_LINE, INSET)}
        >
          {untried.map((change) => (
            <li key={change.name}>
              {change.name} was not tried. {change.problem}
            </li>
          ))}
        </ul>
      ) : null}
      {lessons.length > 0 ? (
        <Section
          title="What its trades in these days show"
          actions={
            <Button
              variant="outline"
              className={BAND_BUTTON}
              aria-expanded={showTrades}
              onClick={() => setShowTrades(!showTrades)}
            >
              {showTrades ? 'Hide each trade' : 'Show each trade'}
            </Button>
          }
        >
          <LessonTable lessons={lessons} />
          {showTrades ? <StudiedTrades trades={trades} setup={setup} /> : null}
        </Section>
      ) : null}
    </>
  )
}

/** Finds changes in the strategy's past trades, and tests each before it is offered. */
export function Improvements({
  setup,
  kind,
  onUse,
}: {
  setup: SavedSetup
  kind: SetupKind
  /** Puts a tested change into the strategy's form, for the trader to save. */
  onUse: (config: SetupConfig) => void
}) {
  const queryClient = useQueryClient()
  const spans = SPANS[kind]
  const [days, setDays] = useState(spans[Math.min(1, spans.length - 1)])
  const tests = useQuery({
    queryKey: TESTS_KEY,
    queryFn: tradeSetupsApi.tests,
    refetchInterval: ({ state }) =>
      state.data?.tests.some((test) => test.status === 'running') ? RUNNING_MS : false,
  })
  // A stock strategy and an option strategy may have the same name.
  const isOwn = ({ request }: PastTest) =>
    request.improve && (request.kind ?? 'stock') === kind && request.setups[0].name === setup.name
  const running = tests.data?.tests.find((test) => test.status === 'running')
  const newest = tests.data?.tests.find((test) => isOwn(test) && test.status !== 'running')
  const result = useQuery({
    queryKey: [...TESTS_KEY, newest?.id],
    queryFn: () => (newest ? tradeSetupsApi.test(newest.id) : null),
    enabled: newest !== undefined,
    staleTime: Number.POSITIVE_INFINITY,
  })
  const start = useMutation({
    mutationFn: () =>
      tradeSetupsApi.startTest({
        setup_ids: [setup.id],
        days: Number(days),
        symbols: [],
        worse_pct: WORSE_PCT[kind],
        improve: true,
      }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: TESTS_KEY }),
    onError: (error) =>
      showToast.error(wordsOf(error, 'The test could not start. Try again in a minute.')),
  })
  const error = tests.error ?? result.error
  const improved = result.data?.result?.improved
  return (
    <>
      <Section
        title="Find improvements"
        detail="Tests the strategy on past days, learns from its trades in the earlier days, and tries each change. The latest days, kept apart, then show whether a change is really better."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Segmented
              aria-label="Trading days to learn from"
              value={days}
              options={spans.map((span) => ({ value: span, label: `${span} days` }))}
              onValueChange={setDays}
            />
            <Button
              className={BAND_BUTTON}
              disabled={!tests.data || running !== undefined || start.isPending}
              onClick={() => start.mutate()}
            >
              Find improvements
            </Button>
          </div>
        }
      >
        {error ? (
          <Problem>
            {wordsOf(error, 'The improvements could not be loaded. Reload the page.')}
          </Problem>
        ) : null}
        {newest?.problem ? <Problem>{newest.problem}</Problem> : null}
        {newest && result.isPending ? <Loading>Loading the improvements</Loading> : null}
        {result.data?.result && improved ? (
          <Result
            key={result.data.id}
            result={result.data.result}
            improved={improved}
            setup={setup}
            onUse={onUse}
          />
        ) : null}
      </Section>
      {running ? (
        <RunningTest
          test={running}
          title={isOwn(running) ? 'Looking for improvements' : 'Another test is running'}
        />
      ) : null}
    </>
  )
}
