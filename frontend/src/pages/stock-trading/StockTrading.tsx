import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  DAYS_KEY,
  dayKey,
  type ListKind,
  STOCK_TRADING_KEY,
  type StockTradingState,
  stateKey,
  stockTradingApi,
} from '@/api/stock-trading'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { DayPicker } from '@/components/stock-trading/DayPicker'
import { DayStocks, NoList } from '@/components/stock-trading/DayStocks'
import { DaySummary, DayTrades } from '@/components/stock-trading/DayTrades'
import { FilterSheet } from '@/components/stock-trading/FilterSheet'
import { LIST_WORDS } from '@/components/stock-trading/listWords'
import { Loading, Problem, Section } from '@/components/stock-trading/Section'
import { useDayTrades } from '@/components/stock-trading/useDayTrades'
import { useShownDay } from '@/components/stock-trading/useShownDay'
import { Button } from '@/components/ui/button'
import { PageHeader } from '@/components/ui/page-header'
import { Spinner } from '@/components/ui/page-loader'
import { INSET, MISSING, RULE_LINE } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { showToast } from '@/utils/toast'

/** While something runs the page looks every few seconds, else once a minute. */
const BUSY_MS = 3_000
const IDLE_MS = 60_000

const RUNNING_WORDS = {
  load: 'Loading NSE data',
  scan: 'Scanning stocks',
  recheck: 'Checking for more stocks',
  swing: 'Making the swing list',
}

function Day({
  kind,
  state,
  date,
  onMake,
}: {
  kind: ListKind
  state: StockTradingState
  date: string
  /** Makes today's list; null while it cannot be made. */
  onMake: (() => void) | null
}) {
  const isToday = date === state.today
  const query = useQuery({
    queryKey: dayKey(kind, date),
    queryFn: () => stockTradingApi.day(kind, date),
    refetchInterval: ({ state: { data } }) =>
      state.running || (data?.making && !data.making.problem) ? BUSY_MS : isToday ? IDLE_MS : false,
  })
  const { traded, error } = useDayTrades(kind, date, isToday)
  if (!query.data || !traded) {
    const failed = query.error ?? error
    return failed ? (
      <Problem>{wordsOf(failed, 'This day could not be loaded. Reload the page.')}</Problem>
    ) : (
      <Loading>Loading the day</Loading>
    )
  }
  const { list } = query.data
  const kept = list?.stocks.filter((stock) => !stock.removed) ?? []
  return (
    <>
      <DaySummary
        traded={traded}
        first={[{ label: 'Shortlisted', value: list?.scanned_at ? kept.length : MISSING }]}
      />
      {list?.scanned_at || list?.problem ? (
        <DayStocks key={date} kind={kind} list={list} isToday={isToday} trades={traded.counted} />
      ) : (
        <NoList kind={kind} state={state} day={query.data} onMake={onMake} />
      )}
      <DayTrades kind={kind} date={date} over={!isToday} traded={traded} />
    </>
  )
}

/** The page once its settings are here. */
function StockTradingDesk({ kind, state }: { kind: ListKind; state: StockTradingState }) {
  const queryClient = useQueryClient()
  const words = LIST_WORDS[kind]
  const [date, setDate] = useShownDay(state)

  const refresh = async () => {
    await queryClient.invalidateQueries({ queryKey: STOCK_TRADING_KEY })
    await queryClient.invalidateQueries({ queryKey: DAYS_KEY })
  }
  // Both only start the work, so the page keeps looking until it is done.
  const load = useMutation({
    mutationFn: () => stockTradingApi.loadNse(kind),
    onSuccess: refresh,
    onError: (error) => showToast.error(wordsOf(error, 'Loading could not start. Try again.')),
  })
  const scan = useMutation({
    mutationFn: () => stockTradingApi.scan(kind),
    onSuccess: refresh,
    onError: (error) => showToast.error(wordsOf(error, words.makeFailed)),
  })
  // Only looks at what the day below has loaded: without a list, its own button makes one.
  const { data: today } = useQuery({
    queryKey: dayKey(kind, state.today),
    queryFn: () => stockTradingApi.day(kind, state.today),
    enabled: false,
  })
  const { nse, running } = state
  const busy = running !== null
  const canMake = !busy && !scan.isPending && nse.ready
  const complete = nse.ready && (nse.delivery_ready || !state.config.filters.delivery?.on)

  return (
    <div data-page-flush className="flex min-w-0 flex-col">
      <PageHeader
        title={words.title}
        actions={
          <FilterSheet
            kind={kind}
            state={state}
            loading={busy || load.isPending}
            onLoad={() => load.mutate()}
          />
        }
      />
      <div className={cn('flex flex-wrap items-center gap-2 border-b py-3', RULE_LINE, INSET)}>
        <DayPicker kind={kind} value={date} today={state.today} onChange={setDate} />
        {state.trading_day && date !== state.today ? (
          <Button variant="outline" className={BAND_BUTTON} onClick={() => setDate(null)}>
            Today
          </Button>
        ) : null}
        {running ? (
          <output className="text-text-2 flex items-center gap-2 text-sm">
            <Spinner />
            {RUNNING_WORDS[running]}
          </output>
        ) : null}
        {date === state.today && state.trading_day && today?.list ? (
          <Button
            variant="outline"
            className={cn(BAND_BUTTON, 'ml-auto')}
            disabled={!canMake}
            onClick={() => scan.mutate()}
          >
            {words.make}
          </Button>
        ) : null}
      </div>
      {state.settings_problem ? <Problem>{state.settings_problem}</Problem> : null}
      {!complete && running !== 'load' ? (
        <Section
          title="NSE's daily figures are not loaded"
          detail={
            nse.problem ??
            `The filters need them. ${nse.days} of ${nse.days_needed} trading days are here.`
          }
          actions={
            <Button
              className={BAND_BUTTON}
              disabled={busy || load.isPending}
              onClick={() => load.mutate()}
            >
              Load NSE data
            </Button>
          }
        />
      ) : null}
      <Day
        key={date}
        kind={kind}
        state={state}
        date={date}
        onMake={canMake ? () => scan.mutate() : null}
      />
    </div>
  )
}

/** The day's stocks to trade the same day, or the ones to keep for days. */
export default function StockTrading({ kind }: { kind: ListKind }) {
  const query = useQuery({
    queryKey: stateKey(kind),
    queryFn: () => stockTradingApi.state(kind),
    refetchInterval: ({ state }) => (state.data?.running ? BUSY_MS : IDLE_MS),
  })
  if (query.data) return <StockTradingDesk kind={kind} state={query.data} />
  const words = LIST_WORDS[kind]
  return (
    <div data-page-flush>
      <PageHeader title={words.title} />
      {query.isError ? (
        <Problem>
          {wordsOf(query.error, `${words.page} could not be loaded. Reload the page.`)}
        </Problem>
      ) : (
        <Loading>Loading the day's stocks</Loading>
      )}
    </div>
  )
}
