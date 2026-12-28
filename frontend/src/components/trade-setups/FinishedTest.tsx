import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Play } from 'lucide-react'
import { type ReactNode, useState } from 'react'
import { type PastTest, type SetupResult, TESTS_KEY, tradeSetupsApi } from '@/api/trade-setups'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { DownloadButton } from '@/components/stock-trading/DownloadButton'
import { fullDayText, monthOf } from '@/components/stock-trading/dates'
import { saveTestTrades } from '@/components/stock-trading/downloads'
import { FigureBand, Money, Won } from '@/components/stock-trading/FigureBand'
import { ResultCalendar } from '@/components/stock-trading/ResultCalendar'
import { Loading, Problem, Section } from '@/components/stock-trading/Section'
import { rupees } from '@/components/trade-desk/format'
import { DAY_ENDS } from '@/components/trade-desk/words'
import { Button } from '@/components/ui/button'
import { Segmented } from '@/components/ui/segmented'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { INSET, MISSING, RULE_LINE } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { showToast } from '@/utils/toast'
import { PriceChecks } from './PriceChecks'
import { RuleComparison } from './RuleComparison'
import { Breakdown, FEW_TRADES, resultsOf, SetupComparison, TradeTable } from './TestResults'
import { namesOf } from './TestTable'

const istDay = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' })

/** What each day made, and the trades of the day chosen. */
function ByDay({
  result,
  byDay,
  playing,
  onPlay,
}: {
  result: SetupResult
  /** Whether its trades run over days, so a day is played with the ones around it. */
  byDay: boolean
  playing: boolean
  onPlay: (day: string) => void
}) {
  const { days, trades } = result
  // The last day that traded is the one most likely to be looked at first.
  const [day, setDay] = useState(
    (days.filter((each) => each.trades > 0).at(-1) ?? days[days.length - 1]).date
  )
  const [month, setMonth] = useState(monthOf(day))
  const chosen = days.find((each) => each.date === day)
  const own = trades.filter((trade) => istDay.format(trade.entry_time * 1000) === day)
  const ended = chosen?.ended ? ` New trades stopped: ${DAY_ENDS[chosen.ended]}.` : ''
  return (
    <ResultCalendar
      label="Result of each day"
      results={days}
      month={month}
      first={monthOf(days[0].date)}
      last={monthOf(days[days.length - 1].date)}
      selected={day}
      onMonth={setMonth}
      onSelect={setDay}
    >
      <Section
        title={fullDayText(day)}
        detail={
          own.length > 0
            ? `${own.length} ${own.length === 1 ? 'trade' : 'trades'}, ${rupees.format(chosen?.net ?? 0)} after charges.${ended}`
            : `No trade was taken on this day.${ended}`
        }
        actions={
          chosen ? (
            <Button
              variant="outline"
              className={BAND_BUTTON}
              disabled={playing}
              onClick={() => onPlay(day)}
            >
              <Play aria-hidden />
              {byDay ? 'Play the days around it' : 'Play this day'}
            </Button>
          ) : null
        }
      >
        {own.length > 0 ? <TradeTable trades={own} label="Trades of the day" /> : null}
      </Section>
    </ResultCalendar>
  )
}

/** A finished test: its figures, a calendar of its days, and where the result came from. */
export function FinishedTest({
  test,
  onPlayed,
  children,
}: {
  test: PastTest
  onPlayed: (replayId: number) => void
  /** What starts its band: the way back to every test. */
  children: ReactNode
}) {
  const queryClient = useQueryClient()
  const [shown, setShown] = useState<number | null>(null)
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
  const play = useMutation({
    mutationFn: (day: string) => tradeSetupsApi.playDay(test.id, day),
    onSuccess: async (id) => {
      await queryClient.invalidateQueries({ queryKey: TESTS_KEY })
      onPlayed(id)
    },
    onError: (error) => showToast.error(wordsOf(error, 'The day could not be played. Try again.')),
  })
  const result = query.data?.result
  const results = result ? resultsOf(result) : []
  // Several strategies are shown together first, because that is how they would run.
  const at = shown ?? results.length - 1
  const setup = results[at]
  return (
    <>
      <div className={cn('flex flex-wrap items-center gap-3 border-b py-3', RULE_LINE, INSET)}>
        {children}
        <h1 className="text-sm font-semibold">{namesOf(test)}</h1>
        {results.length > 1 ? (
          <Segmented
            aria-label="Strategy to look at"
            className="inline-flex max-w-full overflow-x-auto"
            value={String(at)}
            options={results.map((item, index) => ({ value: String(index), label: item.name }))}
            onValueChange={(value) => setShown(Number(value))}
          />
        ) : null}
        <Button
          variant="outline"
          className={cn(BAND_BUTTON, 'ml-auto')}
          disabled={remove.isPending}
          onClick={() => remove.mutate()}
        >
          Delete test
        </Button>
      </div>
      {test.problem ? <Problem>{test.problem}</Problem> : null}
      {query.isError ? (
        <Problem>
          {wordsOf(query.error, 'The results could not be loaded. Reload the page.')}
        </Problem>
      ) : null}
      {query.isPending ? <Loading>Loading the results</Loading> : null}
      {result?.compared ? (
        <>
          <RuleComparison
            compared={result.compared}
            kind={test.request.kind ?? 'stock'}
            setupName={test.request.setups[0].name}
          />
          <PriceChecks result={result} kind={test.request.kind} />
        </>
      ) : null}
      {result && setup ? (
        <>
          <FigureBand
            label="Result"
            figures={[
              { label: 'Profit after charges', value: <Money value={setup.all.net} /> },
              { label: 'Trades won', value: <Won {...setup.all} /> },
              { label: 'Charges', value: rupees.format(setup.all.charges) },
              { label: 'Won for each rupee lost', value: setup.all.profit_factor ?? MISSING },
              { label: 'Largest fall', value: rupees.format(setup.all.largest_fall) },
            ]}
          />
          {setup.all.trades < FEW_TRADES ? (
            <p className={cn('text-warning border-b py-2 text-sm', RULE_LINE, INSET)}>
              Fewer than {FEW_TRADES} trades say little about how a strategy will do. Test more
              days.
            </p>
          ) : null}
          <Tabs defaultValue="days" className="gap-0">
            <div className={cn('overflow-x-auto pt-1', INSET)}>
              <TabsList className="border-b-0">
                <TabsTrigger value="days">By day</TabsTrigger>
                <TabsTrigger value="trades">Every trade</TabsTrigger>
                <TabsTrigger value="why">What made the result</TabsTrigger>
                {results.length > 1 ? (
                  <TabsTrigger value="compare">Strategies compared</TabsTrigger>
                ) : null}
                {result.checks ? <TabsTrigger value="prices">Price checks</TabsTrigger> : null}
              </TabsList>
            </div>
            <div className={cn('border-t', RULE_LINE)}>
              <TabsContent value="days">
                <ByDay
                  key={at}
                  result={setup}
                  byDay={test.request.kind === 'swing'}
                  playing={play.isPending}
                  onPlay={play.mutate}
                />
              </TabsContent>
              <TabsContent value="trades">
                {setup.trades.length > 0 ? (
                  <>
                    <div className={cn('flex justify-end border-b py-2', RULE_LINE, INSET)}>
                      <DownloadButton
                        what="every trade"
                        onSave={() =>
                          saveTestTrades(
                            `past-test-${result.from}-to-${result.to}`,
                            setup.trades,
                            setup.name
                          )
                        }
                      />
                    </div>
                    <TradeTable trades={setup.trades} />
                  </>
                ) : (
                  <p className={cn('text-text-2 py-3 text-sm', INSET)}>No trade was taken.</p>
                )}
              </TabsContent>
              <TabsContent value="why">
                <Breakdown result={setup} />
              </TabsContent>
              {results.length > 1 ? (
                <TabsContent value="compare">
                  <SetupComparison results={results} />
                </TabsContent>
              ) : null}
              <TabsContent value="prices">
                <PriceChecks result={result} kind={test.request.kind} />
              </TabsContent>
            </div>
          </Tabs>
        </>
      ) : null}
    </>
  )
}
