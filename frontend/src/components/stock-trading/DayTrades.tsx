import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CirclePlay, FlaskConical } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router'
import { type SetupKind, setupsKey, TESTS_KEY, tradeSetupsApi } from '@/api/trade-setups'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { ClosedTrades } from '@/components/trade-desk/DeskTrades'
import { RunningTest } from '@/components/trade-setups/TestForm'
import { TradeTable } from '@/components/trade-setups/TestResults'
import { Button } from '@/components/ui/button'
import { EmptyState } from '@/components/ui/empty-state'
import { Segmented } from '@/components/ui/segmented'
import { INSET, MISSING, RULE_LINE } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { showToast } from '@/utils/toast'
import { DownloadButton } from './DownloadButton'
import { saveDeskTrades, saveTestTrades } from './downloads'
import { type BandFigure, FigureBand, Money, Won } from './FigureBand'
import { Section } from './Section'
import type { DayTraded, Source } from './useDayTrades'

const BUSY_MS = 3_000

/** The day in short, and whose trades it is about when there are several. */
export function DaySummary({ traded, first }: { traded: DayTraded; first: BandFigure[] }) {
  const { counted, sources, source, choose } = traded
  return (
    <>
      <FigureBand
        label="The day in short"
        figures={[
          ...first,
          {
            label: 'Traded',
            value:
              sources.length > 0 ? new Set(counted.map((trade) => trade.symbol)).size : MISSING,
          },
          {
            label: 'Trades won',
            value: (
              <Won wins={counted.filter((trade) => trade.net > 0).length} trades={counted.length} />
            ),
          },
          {
            label: 'Profit after charges',
            value: (
              <Money
                value={counted.length ? counted.reduce((sum, trade) => sum + trade.net, 0) : null}
              />
            ),
          },
        ]}
      />
      {sources.length > 1 ? (
        <div className={cn('border-b py-2', RULE_LINE, INSET)}>
          <Segmented
            aria-label="Whose trades"
            className="inline-flex"
            value={source}
            options={sources}
            onValueChange={(value) => choose(value as Source)}
          />
        </div>
      ) : null}
    </>
  )
}

/** Starts a test of the trader's strategies on one day. A swing trade needs more days than that. */
function TestThisDay({ kind, date }: { kind: Exclude<SetupKind, 'swing'>; date: string }) {
  const queryClient = useQueryClient()
  const list = useQuery({ queryKey: TESTS_KEY, queryFn: tradeSetupsApi.tests })
  const setups = useQuery({
    queryKey: setupsKey(kind),
    queryFn: () => tradeSetupsApi.setups(kind),
  })
  const saved = setups.data?.setups ?? []
  const chosen = saved.slice(0, list.data?.most_setups)
  const test = useMutation({
    mutationFn: () =>
      tradeSetupsApi.startTest({
        setup_ids: chosen.map((setup) => setup.id),
        days: 1,
        symbols: [],
        worse_pct: 0.05,
        last_day: date,
      }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: TESTS_KEY }),
    onError: (error) => showToast.error(wordsOf(error, 'The test could not start. Try again.')),
  })
  return (
    <Button
      variant="outline"
      className={BAND_BUTTON}
      disabled={test.isPending || !setups.data || !list.data}
      onClick={() => test.mutate()}
    >
      {chosen.length < saved.length
        ? `Test my first ${chosen.length} strategies on this day`
        : 'Test my strategies on this day'}
    </Button>
  )
}

const NOTHING: Record<SetupKind, string> = {
  stock:
    'Test your strategies on it to see which stocks they would have traded, and the profit of each.',
  swing:
    'A swing trade is kept for days, so test your strategies over several days to see what they would have bought.',
  option:
    'Test your strategies on it to see which options they would have bought, and the profit of each.',
}

/** A test that is running, which this day may be part of. */
function Testing({ children }: { children: ReactNode }) {
  const { data } = useQuery({
    queryKey: TESTS_KEY,
    queryFn: tradeSetupsApi.tests,
    refetchInterval: ({ state }) =>
      state.data?.tests.some((test) => test.status === 'running') ? BUSY_MS : false,
  })
  const running = data?.tests.find((each) => each.status === 'running')
  return running ? <RunningTest test={running} title="Test running" /> : children
}

/** The trades of the day, and a way to test the strategies on it when there are none. */
export function DayTrades({
  kind,
  date,
  over,
  traded,
}: {
  kind: SetupKind
  date: string
  over: boolean
  traded: DayTraded
}) {
  const { desk, tests, tested, own, source } = traded
  const file = `${kind === 'stock' ? 'intraday' : kind}-trades-${date}`
  return (
    <>
      {tested.length > 0 ? (
        <Section
          title="Trades"
          detail="What your strategies would have traded that day."
          actions={<DownloadButton what="the trades" onSave={() => saveTestTrades(file, tested)} />}
        >
          <TradeTable trades={tested} label="Trades" />
        </Section>
      ) : source === 'test' ? (
        <Section
          title="Trades"
          detail={`${tests.map((each) => each.setup).join(', ')}: no trade on this day.`}
        />
      ) : own.length > 0 ? (
        <ClosedTrades
          trades={own}
          title="Trades"
          actions={<DownloadButton what="the trades" onSave={() => saveDeskTrades(file, own)} />}
        />
      ) : kind === 'option' && !over ? (
        <EmptyState
          icon={CirclePlay}
          title="No option was traded yet today"
          description="Trades show here as the option strategies you have started make them."
          action={
            <Button variant="outline" className={BAND_BUTTON} asChild>
              <Link to="/option-trading/run">Run Option Strategies</Link>
            </Button>
          }
        />
      ) : null}
      {over ? (
        <Testing>
          {desk.length === 0 && tests.length === 0 ? (
            <EmptyState
              icon={FlaskConical}
              title="Nothing was traded on this day"
              description={NOTHING[kind]}
              action={
                kind === 'swing' ? (
                  <Button variant="outline" className={BAND_BUTTON} asChild>
                    <Link to="/stock-trading/past-tests?kind=swing">Open Past Tests</Link>
                  </Button>
                ) : (
                  <TestThisDay kind={kind} date={date} />
                )
              }
            />
          ) : null}
        </Testing>
      ) : null}
    </>
  )
}
