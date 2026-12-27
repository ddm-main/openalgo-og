import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { FlaskConical, ListFilter } from 'lucide-react'
import { useState } from 'react'
import { useSearchParams } from 'react-router'
import {
  DAYS_KEY,
  type DayList,
  type DayStock,
  dayKey,
  STOCK_TRADING_KEY,
  type StockDay,
  type StockTradingState,
  stockTradingApi,
} from '@/api/stock-trading'
import { DESK_KEY, type DeskTrade, type TradeMode, tradeDeskApi } from '@/api/trade-desk'
import {
  setupsKey,
  TESTED_DAY_KEY,
  TESTS_KEY,
  type TestedDay,
  tradeSetupsApi,
} from '@/api/trade-setups'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { DayPicker } from '@/components/stock-trading/DayPicker'
import { FigureBand, Money, Won } from '@/components/stock-trading/FigureBand'
import { FilterSheet } from '@/components/stock-trading/FilterSheet'
import { Loading, Problem, Section } from '@/components/stock-trading/Section'
import { ByTheClose, type StockColumn, StockTable } from '@/components/stock-trading/StockTable'
import { ClosedTrades } from '@/components/trade-desk/DeskTrades'
import { timeText } from '@/components/trade-desk/format'
import { RunningTest } from '@/components/trade-setups/TestForm'
import { TradeTable } from '@/components/trade-setups/TestResults'
import { Button } from '@/components/ui/button'
import { EmptyState } from '@/components/ui/empty-state'
import { PageHeader } from '@/components/ui/page-header'
import { Spinner } from '@/components/ui/page-loader'
import { Progress } from '@/components/ui/progress'
import { Segmented } from '@/components/ui/segmented'
import { INSET, MISSING, RULE_LINE } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { showToast } from '@/utils/toast'

const TITLE = 'Intraday stocks'
/** While something runs the page looks every few seconds, else once a minute. */
const BUSY_MS = 3_000
const IDLE_MS = 60_000
const DATE = /^\d{4}-\d{2}-\d{2}$/

const RUNNING_WORDS = {
  load: 'Loading NSE data',
  scan: 'Scanning stocks',
  recheck: 'Checking for more stocks',
}

type Source = TradeMode | 'test'
const SOURCES: { value: Source; label: string }[] = [
  { value: 'live', label: 'Live' },
  { value: 'sandbox', label: 'Sandbox' },
  { value: 'test', label: 'Past test' },
]

/** One trade as this page adds them up, wherever it was made. */
interface Counted {
  symbol: string
  net: number
}

const countedOf = (source: Source, desk: DeskTrade[], tests: TestedDay[]): Counted[] =>
  source === 'test'
    ? tests.flatMap((test) => test.trades.map(({ symbol, net }) => ({ symbol, net })))
    : desk
        .filter((trade) => trade.mode === source)
        .map((trade) => ({ symbol: trade.symbol, net: trade.money }))

function listDetail(list: DayList): string {
  const missed = list.not_checked > 0 ? ` ${list.not_checked} had no price.` : ''
  if (list.made_later) {
    return `Worked out afterwards from that day's prices, with the filters saved at that time.${missed}`
  }
  return list.scanned_at && list.checked_at
    ? `Scanned at ${timeText(list.scanned_at)}, last checked at ${timeText(list.checked_at)}.${missed}`
    : ''
}

/** The day's stocks: what was listed, and what trading them made. */
function Stocks({ day, isToday, trades }: { day: StockDay; isToday: boolean; trades: Counted[] }) {
  const queryClient = useQueryClient()
  const [shown, setShown] = useState('all')
  const setRemoved = useMutation({
    mutationFn: (stock: DayStock) => stockTradingApi.setRemoved(stock.id, !stock.removed),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: DAYS_KEY }),
    onError: (error) =>
      showToast.error(wordsOf(error, 'The list could not be changed. Try again.')),
  })
  const { list } = day
  if (!list) return null
  const own = (stock: DayStock) => trades.filter((trade) => trade.symbol === stock.symbol)
  const traded = list.stocks.filter((stock) => own(stock).length > 0)
  const stocks =
    shown === 'traded'
      ? traded
      : shown === 'not'
        ? list.stocks.filter((stock) => !traded.includes(stock))
        : list.stocks
  const columns: StockColumn<DayStock>[] = [
    {
      title: 'Listed at',
      of: (stock) => <span className="font-mono">{timeText(stock.joined_at)}</span>,
    },
  ]
  if (list.stocks.some((stock) => stock.day_close !== null)) {
    columns.push({
      title: 'Move to close',
      right: true,
      of: (stock) => <ByTheClose stock={stock} close={stock.day_close} />,
    })
  }
  if (trades.length > 0) {
    columns.push({
      title: 'Trades',
      right: true,
      of: (stock) => <span className="font-mono">{own(stock).length || MISSING}</span>,
    })
    columns.push({
      title: 'Profit',
      right: true,
      of: (stock) => (
        <span className="font-mono">
          <Money
            value={own(stock).length ? own(stock).reduce((sum, trade) => sum + trade.net, 0) : null}
          />
        </span>
      ),
    })
  }
  if (isToday) {
    columns.push({
      title: 'Remove or put back',
      hidden: true,
      right: true,
      of: (stock) => (
        <Button
          variant="outline"
          size="sm"
          aria-label={`${stock.removed ? 'Put back' : 'Remove'} ${stock.symbol}`}
          disabled={setRemoved.isPending}
          onClick={() => setRemoved.mutate(stock)}
        >
          {stock.removed ? 'Put back' : 'Remove'}
        </Button>
      ),
    })
  }
  return (
    <Section
      title="Stocks"
      detail={listDetail(list)}
      actions={
        traded.length > 0 ? (
          <Segmented
            aria-label="Stocks to show"
            value={shown}
            options={[
              { value: 'all', label: `All ${list.stocks.length}` },
              { value: 'traded', label: `Traded ${traded.length}` },
              { value: 'not', label: `Not traded ${list.stocks.length - traded.length}` },
            ]}
            onValueChange={setShown}
          />
        ) : null
      }
    >
      {list.problem ? <Problem>{list.problem}</Problem> : null}
      {stocks.length > 0 ? (
        <StockTable
          stocks={stocks}
          label="Stocks"
          isMuted={(stock) => stock.removed}
          columns={columns}
        />
      ) : list.scanned_at ? (
        <EmptyState icon={ListFilter} title="No stock passed your filters" />
      ) : null}
    </Section>
  )
}

/** What a day without a list offers: a scan now, or working the list out from past prices. */
function NoList({ state, day }: { state: StockTradingState; day: StockDay }) {
  const queryClient = useQueryClient()
  const make = useMutation({
    mutationFn: () => stockTradingApi.makeList(day.date),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: DAYS_KEY }),
    onError: (error) =>
      showToast.error(wordsOf(error, 'The list could not be started. Try again.')),
  })
  const making = day.making?.problem ? null : day.making
  if (making?.date === day.date) {
    return (
      <Section
        title="Finding that day's stocks"
        detail={`${making.stage}.${making.total > 0 ? ` ${making.done} of ${making.total} stocks.` : ''} You can leave this page.`}
      >
        <div className={cn('py-3', INSET)}>
          <Progress
            aria-label="Stocks looked at"
            tone="accent"
            value={making.total > 0 ? making.done : undefined}
            max={making.total || 100}
          />
        </div>
      </Section>
    )
  }
  if (day.date === state.today) {
    return (
      <EmptyState
        icon={ListFilter}
        title="No list yet today"
        description={
          !state.trading_day
            ? 'The market is closed today.'
            : state.enabled
              ? `The scan runs at ${state.config.scan_time}.`
              : 'The daily scan is off. Turn it on in Configure, or press Scan now.'
        }
      />
    )
  }
  return (
    <>
      {day.making?.problem && day.making.date === day.date ? (
        <Problem>{day.making.problem}</Problem>
      ) : null}
      <EmptyState
        icon={ListFilter}
        title="No scan ran on this day"
        description="OpenAlgo can work out which stocks your filters would have listed, from the real prices of that day."
        action={
          <Button
            className={BAND_BUTTON}
            disabled={make.isPending || making !== null}
            onClick={() => make.mutate()}
          >
            Find that day's stocks
          </Button>
        }
      />
    </>
  )
}

/** The trades of the day, and a way to test the strategies on it when there are none. */
function Trades({
  date,
  over,
  source,
  desk,
  tests,
}: {
  date: string
  over: boolean
  source: Source
  desk: DeskTrade[]
  tests: TestedDay[]
}) {
  const queryClient = useQueryClient()
  const list = useQuery({
    queryKey: TESTS_KEY,
    queryFn: tradeSetupsApi.tests,
    enabled: over,
    refetchInterval: ({ state }) =>
      state.data?.tests.some((test) => test.status === 'running') ? BUSY_MS : false,
  })
  const setups = useQuery({
    queryKey: setupsKey('stock'),
    queryFn: () => tradeSetupsApi.setups('stock'),
    enabled: over,
  })
  const test = useMutation({
    mutationFn: () =>
      tradeSetupsApi.startTest({
        setup_ids: (setups.data?.setups ?? [])
          .slice(0, list.data?.most_setups)
          .map((setup) => setup.id),
        days: 1,
        symbols: [],
        worse_pct: 0.05,
        last_day: date,
      }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: TESTS_KEY }),
    onError: (error) => showToast.error(wordsOf(error, 'The test could not start. Try again.')),
  })
  const running = list.data?.tests.find((each) => each.status === 'running')
  const tested = tests.flatMap((each) =>
    each.trades.map((trade) => ({ ...trade, setup: each.setup }))
  )
  const own = desk.filter((trade) => trade.mode === source)
  return (
    <>
      {running ? <RunningTest test={running} title="Test running" /> : null}
      {source === 'test' ? (
        tested.length > 0 ? (
          <Section title="Trades" detail="What your strategies would have traded that day.">
            <TradeTable trades={tested} label="Trades" />
          </Section>
        ) : tests.length > 0 ? (
          <Section
            title="Trades"
            detail={`${tests.map((each) => each.setup).join(', ')}: no trade on this day.`}
          />
        ) : null
      ) : own.length > 0 ? (
        <ClosedTrades trades={own} title="Trades" />
      ) : null}
      {over && desk.length === 0 && tests.length === 0 && !running ? (
        <EmptyState
          icon={FlaskConical}
          title="Nothing was traded on this day"
          description="Test your strategies on it to see which stocks they would have traded, and the profit of each."
          action={
            <Button
              variant="outline"
              className={BAND_BUTTON}
              disabled={test.isPending || !setups.data || !list.data}
              onClick={() => test.mutate()}
            >
              Test my strategies on this day
            </Button>
          }
        />
      ) : null}
    </>
  )
}

function Day({ state, date }: { state: StockTradingState; date: string }) {
  const [asked, setAsked] = useState<Source | null>(null)
  const isToday = date === state.today
  const query = useQuery({
    queryKey: dayKey(date),
    queryFn: () => stockTradingApi.day(date),
    refetchInterval: ({ state: { data } }) =>
      state.running || (data?.making && !data.making.problem) ? BUSY_MS : isToday ? IDLE_MS : false,
  })
  const desk = useQuery({
    queryKey: [...DESK_KEY, 'day', 'stock', date],
    queryFn: () => tradeDeskApi.day(['stock'], date),
    refetchInterval: isToday ? IDLE_MS : false,
  })
  const tests = useQuery({
    queryKey: [...TESTED_DAY_KEY, 'stock', date],
    queryFn: () => tradeSetupsApi.testedDay('stock', date),
    enabled: !isToday,
  })
  const error = query.error ?? desk.error ?? tests.error
  if (!query.data || !desk.data || (!isToday && !tests.data)) {
    return error ? (
      <Problem>{wordsOf(error, 'This day could not be loaded. Reload the page.')}</Problem>
    ) : (
      <Loading>Loading the day</Loading>
    )
  }
  const tested = tests.data ?? []
  const has: Record<Source, boolean> = {
    live: desk.data.some((trade) => trade.mode === 'live'),
    sandbox: desk.data.some((trade) => trade.mode === 'sandbox'),
    test: tested.length > 0,
  }
  const sources = SOURCES.filter(({ value }) => has[value])
  const source = asked && has[asked] ? asked : (sources[0]?.value ?? 'sandbox')
  const trades = countedOf(source, desk.data, tested)
  const { list } = query.data
  const kept = list?.stocks.filter((stock) => !stock.removed) ?? []
  const names = new Set(trades.map((trade) => trade.symbol))
  return (
    <>
      <FigureBand
        label="The day in short"
        figures={[
          { label: 'Shortlisted', value: list?.scanned_at ? kept.length : MISSING },
          { label: 'Traded', value: sources.length > 0 ? names.size : MISSING },
          {
            label: 'Trades won',
            value: (
              <Won wins={trades.filter((trade) => trade.net > 0).length} trades={trades.length} />
            ),
          },
          {
            label: 'Profit after charges',
            value: (
              <Money
                value={trades.length ? trades.reduce((sum, trade) => sum + trade.net, 0) : null}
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
            onValueChange={(value) => setAsked(value as Source)}
          />
        </div>
      ) : null}
      {list?.scanned_at || list?.problem ? (
        <Stocks key={date} day={query.data} isToday={isToday} trades={trades} />
      ) : (
        <NoList state={state} day={query.data} />
      )}
      <Trades date={date} over={!isToday} source={source} desk={desk.data} tests={tested} />
    </>
  )
}

/** The page once its settings are here. */
function StockTradingDesk({ state }: { state: StockTradingState }) {
  const queryClient = useQueryClient()
  const [params, setParams] = useSearchParams()
  const asked = params.get('day') ?? ''
  const date =
    DATE.test(asked) && asked <= state.today
      ? asked
      : state.trading_day
        ? state.today
        : state.last_trading_day

  const refresh = async () => {
    await queryClient.invalidateQueries({ queryKey: STOCK_TRADING_KEY })
    await queryClient.invalidateQueries({ queryKey: DAYS_KEY })
  }
  // Both only start the work, so the page keeps looking until it is done.
  const load = useMutation({
    mutationFn: stockTradingApi.loadNse,
    onSuccess: refresh,
    onError: (error) => showToast.error(wordsOf(error, 'Loading could not start. Try again.')),
  })
  const scan = useMutation({
    mutationFn: stockTradingApi.scan,
    onSuccess: refresh,
    onError: (error) => showToast.error(wordsOf(error, 'The scan could not start. Try again.')),
  })
  const { nse, running } = state
  const busy = running !== null
  const complete = nse.ready && (nse.delivery_ready || !state.config.filters.delivery?.on)

  return (
    <div data-page-flush className="flex min-w-0 flex-col">
      <PageHeader
        title={TITLE}
        actions={
          <FilterSheet
            state={state}
            loading={busy || load.isPending}
            onLoad={() => load.mutate()}
          />
        }
      />
      <div className={cn('flex flex-wrap items-center gap-2 border-b py-3', RULE_LINE, INSET)}>
        <DayPicker
          value={date}
          today={state.today}
          onChange={(next) => setParams({ day: next }, { replace: true })}
        />
        {state.trading_day && date !== state.today ? (
          <Button
            variant="outline"
            className={BAND_BUTTON}
            onClick={() => setParams({}, { replace: true })}
          >
            Today
          </Button>
        ) : null}
        {running ? (
          <output className="text-text-2 flex items-center gap-2 text-sm">
            <Spinner />
            {RUNNING_WORDS[running]}
          </output>
        ) : null}
        {date === state.today && state.trading_day ? (
          <Button
            variant="outline"
            className={cn(BAND_BUTTON, 'ml-auto')}
            disabled={busy || scan.isPending || !nse.ready}
            onClick={() => scan.mutate()}
          >
            Scan now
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
      <Day key={date} state={state} date={date} />
    </div>
  )
}

export default function StockTrading() {
  const query = useQuery({
    queryKey: STOCK_TRADING_KEY,
    queryFn: stockTradingApi.state,
    refetchInterval: ({ state }) => (state.data?.running ? BUSY_MS : IDLE_MS),
  })
  if (query.data) return <StockTradingDesk state={query.data} />
  return (
    <div data-page-flush>
      <PageHeader title={TITLE} />
      {query.isError ? (
        <Problem>
          {wordsOf(query.error, 'Intraday Stocks could not be loaded. Reload the page.')}
        </Problem>
      ) : (
        <Loading>Loading the day's stocks</Loading>
      )}
    </div>
  )
}
