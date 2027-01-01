import { useQuery } from '@tanstack/react-query'
import { ChevronRight, CirclePlay } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import {
  type DayList,
  dayKey,
  STOCK_TRADING_KEY,
  type StockDay,
  type StockTradingState,
  stockTradingApi,
} from '@/api/stock-trading'
import { type Desk, type DeskTrade, deskKey, tradeDeskApi } from '@/api/trade-desk'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { DayPicker } from '@/components/stock-trading/DayPicker'
import { DayStocks, isMade, NoList } from '@/components/stock-trading/DayStocks'
import { DaySummary, DayTrades } from '@/components/stock-trading/DayTrades'
import { DownloadButton } from '@/components/stock-trading/DownloadButton'
import { saveDeskTrades } from '@/components/stock-trading/downloads'
import { type BandFigure, FigureBand, Money, Won } from '@/components/stock-trading/FigureBand'
import { STOCK_KINDS } from '@/components/stock-trading/holds'
import { Loading, Problem, Section } from '@/components/stock-trading/Section'
import { hasFigures, StockSettings } from '@/components/stock-trading/StockSettings'
import { isAbout, nowOf } from '@/components/stock-trading/stockNow'
import { useDayTrades } from '@/components/stock-trading/useDayTrades'
import { useShownDay } from '@/components/stock-trading/useShownDay'
import { useStockJobs } from '@/components/stock-trading/useStockJobs'
import { DeskEvents } from '@/components/trade-desk/DeskEvents'
import { ClosedTrades, OpenTrades } from '@/components/trade-desk/DeskTrades'
import { MorningReview } from '@/components/trade-desk/MorningReview'
import { PlaceOrder } from '@/components/trade-desk/PlaceOrder'
import { ReadyLine } from '@/components/trade-desk/ReadyLine'
import { StartFresh } from '@/components/trade-desk/StartFresh'
import { DAY_ENDS } from '@/components/trade-desk/words'
import { Button } from '@/components/ui/button'
import { Spinner } from '@/components/ui/page-loader'
import { INSET, MISSING, RULE_LINE } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'

/** While a job runs or a trade is open the page looks every few seconds, else now and then. */
const BUSY_MS = 3_000
const IDLE_MS = 30_000

const RUNNING_WORDS: Record<NonNullable<StockTradingState['running']>, string> = {
  load: 'Loading NSE data',
  scan: 'Scanning stocks',
  recheck: 'Checking for more stocks',
  swing: 'Finding swing stocks',
  check: "Checking swing stocks against today's prices",
  lists: 'Scanning stocks',
}

/** What stops a strategy today, one line each, so nothing has to be searched for. */
function problemsOf({ runs, events, open, closed }: Desk): string[] {
  const stopped = runs.flatMap((run) =>
    run.blocked
      ? [`${run.name}: ${run.note}`]
      : run.ended
        ? [
            `${run.name} opens no more trades today. Its limit was reached: ${DAY_ENDS[run.ended] ?? run.ended}.`,
          ]
        : []
  )
  const held = new Set(open.map((trade) => trade.signal_symbol))
  // What was wrong with a trade ends with that trade.
  const done = closed.map((trade) => trade.signal_symbol).filter((symbol) => !held.has(symbol))
  const said = events
    .filter(({ tone, text }) => tone === 'problem' && !done.some((symbol) => isAbout(text, symbol)))
    .map((event) => event.text)
  // The newest two; the rest stay under What happened.
  return [...new Set([...stopped, ...said.slice(0, 2)])]
}

const listedIn = (list: DayList | null) =>
  isMade(list) ? list.stocks.filter((stock) => !stock.removed).length : MISSING

/** Practice money and real money are never added up together. */
function figuresOf(desk: Desk, list: DayList | null): BandFigure[] {
  const { runs, open, closed } = desk
  const total = (mode: 'sandbox' | 'live') => {
    const own = runs.filter((run) => run.mode === mode)
    return own.length > 0 ? own.reduce((sum, run) => sum + run.money, 0) : null
  }
  const figures: BandFigure[] = [
    { label: 'Stocks listed', value: listedIn(list) },
    { label: 'Strategies running', value: new Set(runs.map((run) => run.setup_id)).size },
    { label: 'Open trades', value: open.length },
    {
      label: 'Trades won',
      value: <Won wins={closed.filter((trade) => trade.money > 0).length} trades={closed.length} />,
    },
    { label: 'Sandbox profit', value: <Money value={total('sandbox')} /> },
  ]
  if (total('live') !== null) {
    figures.push({ label: 'Live profit', value: <Money value={total('live')} /> })
  }
  return figures
}

const counted = ({ signal_symbol, money }: DeskTrade) => ({ symbol: signal_symbol, net: money })

/** What was done today and why, out of the way until it is asked for. */
function WhatHappened({ desk }: { desk: Desk }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button
        type="button"
        aria-expanded={open}
        className={cn(
          'hover:bg-raised flex min-h-11 w-full items-center gap-2 border-b text-left text-sm font-medium',
          RULE_LINE,
          INSET
        )}
        onClick={() => setOpen(!open)}
      >
        <ChevronRight aria-hidden className={cn('size-4 shrink-0', open && 'rotate-90')} />
        What happened
        <span className="text-text-2 font-normal">{desk.events.length} today</span>
      </button>
      {open ? (
        <>
          {desk.events.length > 0 ? <DeskEvents events={desk.events} /> : null}
          <MorningReview />
        </>
      ) : null}
    </>
  )
}

/** Today: what is held, what every stock is doing, and what was closed. */
function Now({ state, day, desk }: { state: StockTradingState; day: StockDay; desk: Desk }) {
  const { list } = day
  return (
    <>
      <FigureBand label="Today in short" figures={figuresOf(desk, list)} />
      {problemsOf(desk).map((words) => (
        <Problem key={words}>{words}</Problem>
      ))}
      {desk.runs.length === 0 ? (
        <Section
          title="No strategy is running"
          detail="Start one in Sandbox to trade these stocks with practice money."
          actions={
            <Button variant="outline" className={BAND_BUTTON} asChild>
              <Link to="/stock-trading/strategies">
                <CirclePlay aria-hidden />
                Open Strategies
              </Link>
            </Button>
          }
        />
      ) : null}
      {desk.open.length > 0 ? <OpenTrades trades={desk.open} /> : null}
      {isMade(list) ? (
        <DayStocks
          list={list}
          isToday
          scanTime={state.configs.stock.scan_time}
          trades={[...desk.open, ...desk.closed].map(counted)}
          orderOf={
            state.trading_day && !desk.over
              ? (stock) => <PlaceOrder stock={stock} desk={desk} />
              : undefined
          }
          nowOf={(stock) => {
            const { words, why } = nowOf(stock, desk)
            return (
              <span className="block min-w-32 whitespace-normal">
                {words}
                {why ? <span className="text-text-2 block text-xs">{why}</span> : null}
              </span>
            )
          }}
        />
      ) : (
        <NoList state={state} day={day} />
      )}
      {desk.closed.length > 0 ? (
        <ClosedTrades
          trades={desk.closed}
          actions={
            <DownloadButton
              what="the trades"
              onSave={() => saveDeskTrades(`stock-trades-${state.today}`, desk.closed)}
            />
          }
        />
      ) : null}
      <WhatHappened desk={desk} />
    </>
  )
}

/** A day that is over: its stocks, and what trading them made or would have made. */
function Earlier({ state, day, desk }: { state: StockTradingState; day: StockDay; desk: Desk }) {
  const { date, list } = day
  const { traded, error } = useDayTrades(STOCK_KINDS, date, false)
  if (!traded) {
    return error ? (
      <Problem>{wordsOf(error, 'This day could not be loaded. Reload the page.')}</Problem>
    ) : (
      <Loading>Loading the day</Loading>
    )
  }
  // While the market is closed this is the day the page opens on, so what is held shows here.
  const held = !state.trading_day && date === state.last_trading_day ? desk.open : []
  return (
    <>
      <DaySummary traded={traded} first={[{ label: 'Stocks listed', value: listedIn(list) }]} />
      {held.length > 0 ? <OpenTrades trades={held} /> : null}
      {isMade(list) ? (
        <DayStocks list={list} isToday={false} trades={traded.counted} />
      ) : (
        <NoList state={state} day={day} />
      )}
      <DayTrades section="stock" date={date} over traded={traded} />
    </>
  )
}

function Day({ state, date }: { state: StockTradingState; date: string }) {
  const isToday = date === state.today
  const day = useQuery({
    queryKey: dayKey(date),
    queryFn: () => stockTradingApi.day(date),
    refetchInterval: ({ state: { data } }) =>
      state.running || (data?.making && !data.making.problem) ? BUSY_MS : isToday ? IDLE_MS : false,
  })
  const desk = useQuery({
    queryKey: deskKey(STOCK_KINDS),
    queryFn: () => tradeDeskApi.desk(STOCK_KINDS),
    refetchInterval: ({ state: { data } }) =>
      data?.open.length || data?.ordered.length ? BUSY_MS : IDLE_MS,
  })
  const error = day.error ?? desk.error
  if (!day.data || !desk.data) {
    return error ? (
      <Problem>{wordsOf(error, 'This day could not be loaded. Reload the page.')}</Problem>
    ) : (
      <Loading>Loading the day</Loading>
    )
  }
  const Shown = isToday ? Now : Earlier
  return (
    <>
      {error ? (
        <Problem>
          What you see may be old, because the last update failed. OpenAlgo keeps managing your
          trades while it runs.
        </Problem>
      ) : null}
      <Shown state={state} day={day.data} desk={desk.data} />
    </>
  )
}

/** The page once its settings are here. */
function TodayDesk({ state }: { state: StockTradingState }) {
  const [date, setDate] = useShownDay(state)
  const { load, scan } = useStockJobs()
  const { nse, running } = state
  return (
    <>
      <div className={cn('flex flex-wrap items-center gap-2 border-b py-3', RULE_LINE, INSET)}>
        <DayPicker counts value={date} today={state.today} onChange={setDate} />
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
        <div className="ml-auto flex items-center gap-2">
          {state.trading_day && date === state.today ? (
            <Button
              variant="outline"
              className={BAND_BUTTON}
              disabled={running !== null || scan.isPending || !nse.ready}
              onClick={() => scan.mutate()}
            >
              Scan now
            </Button>
          ) : null}
          <StartFresh />
          <StockSettings />
        </div>
      </div>
      {date === state.today || !state.trading_day ? (
        <ReadyLine kinds={STOCK_KINDS} section="stock" />
      ) : null}
      {state.settings_problem ? <Problem>{state.settings_problem}</Problem> : null}
      {hasFigures(state) || running === 'load' ? null : (
        <Section
          title="NSE's daily figures are not loaded"
          detail={
            nse.problem ??
            `The filters need them. ${nse.days} of ${nse.days_needed} trading days are here.`
          }
          actions={
            <Button
              className={BAND_BUTTON}
              disabled={running !== null || load.isPending}
              onClick={() => load.mutate()}
            >
              Load NSE data
            </Button>
          }
        />
      )}
      <Day key={date} state={state} date={date} />
    </>
  )
}

/** One day of stock trading: its stocks, what they are traded for, and every trade. */
export default function Today() {
  const query = useQuery({
    queryKey: STOCK_TRADING_KEY,
    queryFn: stockTradingApi.state,
    refetchInterval: ({ state }) => (state.data?.running ? BUSY_MS : IDLE_MS),
  })
  return (
    <div data-page-flush className="flex min-w-0 flex-col">
      {/* The top bar shows the page's name; this is its heading for a screen reader. */}
      <h1 className="sr-only">Today</h1>
      {query.data ? (
        <TodayDesk state={query.data} />
      ) : query.isError ? (
        <Problem>{wordsOf(query.error, 'The page could not be loaded. Reload it.')}</Problem>
      ) : (
        <Loading>Loading the day's stocks</Loading>
      )}
    </div>
  )
}
