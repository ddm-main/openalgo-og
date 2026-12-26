import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CircleAlert, ListFilter } from 'lucide-react'
import { type ReactNode, useState } from 'react'
import {
  STOCK_TRADING_KEY,
  type StockTradingState,
  stockTradingApi,
  type TodaysStock,
  type TrialResult,
} from '@/api/stock-trading'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { FilterForm } from '@/components/stock-trading/FilterForm'
import { configFrom, draftFrom, type FilterDraft } from '@/components/stock-trading/filterDraft'
import { StockTable } from '@/components/stock-trading/StockTable'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { EmptyState } from '@/components/ui/empty-state'
import { PageHeader } from '@/components/ui/page-header'
import { Spinner } from '@/components/ui/page-loader'
import { Switch } from '@/components/ui/switch'
import { INSET, RULE_LINE } from '@/lib/classes'
import { cn } from '@/lib/utils'
import { showToast } from '@/utils/toast'

/** While something runs the page looks every few seconds, else once a minute. */
const BUSY_MS = 3_000
const IDLE_MS = 60_000

const RUNNING_WORDS = {
  load: 'Loading NSE data',
  scan: 'Scanning stocks',
  recheck: 'Checking for more stocks',
}

const clock = new Intl.DateTimeFormat('en-IN', {
  hour: 'numeric',
  minute: '2-digit',
  timeZone: 'Asia/Kolkata',
})
const longDate = new Intl.DateTimeFormat('en-IN', {
  day: 'numeric',
  month: 'long',
  year: 'numeric',
  timeZone: 'UTC',
})

const timeOf = (iso: string) => clock.format(new Date(iso))
const dateOf = (day: string) => longDate.format(new Date(day))
const wordsOf = (error: unknown, fallback: string) =>
  error instanceof Error && error.message ? error.message : fallback

function Section({
  title,
  detail,
  actions,
  children,
}: {
  title: string
  detail?: string
  actions?: ReactNode
  children?: ReactNode
}) {
  return (
    <section aria-label={title} className={cn('bg-surface border-b', RULE_LINE)}>
      <div
        className={cn(
          'flex flex-wrap items-center gap-x-4 gap-y-2 border-b py-2',
          RULE_LINE,
          INSET
        )}
      >
        <div className="min-w-0 flex-1 basis-64">
          <h2 className="text-sm leading-5 font-semibold">{title}</h2>
          {detail ? <p className="text-text-2 text-sm leading-5">{detail}</p> : null}
        </div>
        {actions}
      </div>
      {children}
    </section>
  )
}

function Problem({ children }: { children: ReactNode }) {
  return (
    <div className={cn('py-3', INSET)}>
      <Alert variant="destructive">
        <CircleAlert />
        <AlertDescription>{children}</AlertDescription>
      </Alert>
    </div>
  )
}

function nseDetail({ nse, running }: StockTradingState): string {
  if (nse.ready && nse.latest) {
    return `Market cap and 30-day volume are up to date, to ${dateOf(nse.latest)}.`
  }
  const held = `${nse.days} of ${nse.days_needed} trading days loaded.`
  return running === 'load' ? `Downloading from NSE. ${held}` : `${held} Filters need all of them.`
}

function listDetail({ list, trading_day, enabled, config }: StockTradingState): string {
  if (list?.scanned_at && list.checked_at) {
    const missed = list.not_checked > 0 ? ` ${list.not_checked} had no price.` : ''
    return `Scanned at ${timeOf(list.scanned_at)}, last checked at ${timeOf(list.checked_at)}. ${list.checked} stocks checked.${missed}`
  }
  if (!trading_day) return 'The market is closed today.'
  return enabled
    ? `The scan runs at ${config.scan_time}.`
    : 'Turn on Run every trading day, or press Scan now.'
}

/** The page once its settings are here. They fill the form once, so a later look never undoes typing. */
function StockTradingDesk({ state }: { state: StockTradingState }) {
  const queryClient = useQueryClient()
  const [draft, setDraft] = useState<FilterDraft>(() => draftFrom(state.config))
  const [trial, setTrial] = useState<TrialResult | null>(null)

  const refresh = () => queryClient.invalidateQueries({ queryKey: STOCK_TRADING_KEY })
  const failed = (fallback: string) => (error: unknown) => showToast.error(wordsOf(error, fallback))

  const save = useMutation({
    mutationFn: (enabled: boolean) => {
      const config = configFrom(draft)
      if (!config) throw new Error('Fill in every number before saving.')
      return stockTradingApi.save(config, enabled)
    },
    onSuccess: () => {
      showToast.success('Filters saved.')
      return refresh()
    },
    onError: failed('The filters could not be saved. Try again.'),
  })
  // react-doctor-disable-next-line react-doctor/query-mutation-missing-invalidation -- /api/try only reads NSE figures and stores nothing, so no query goes stale
  const tryFilters = useMutation({
    mutationFn: () => {
      const config = configFrom(draft)
      if (!config) throw new Error('Fill in every number before trying the filters.')
      return stockTradingApi.tryFilters(config)
    },
    onSuccess: setTrial,
    onError: failed('The filters could not be tried. Try again.'),
  })
  // Both only start the work, so the page keeps looking until it is done.
  const load = useMutation({
    mutationFn: stockTradingApi.loadNse,
    onSuccess: refresh,
    onError: failed('Loading could not start. Try again.'),
  })
  const scan = useMutation({
    mutationFn: stockTradingApi.scan,
    onSuccess: refresh,
    onError: failed('The scan could not start. Try again.'),
  })
  const setRemoved = useMutation({
    mutationFn: (stock: TodaysStock) => stockTradingApi.setRemoved(stock.id, !stock.removed),
    onSuccess: refresh,
    onError: failed('The list could not be changed. Try again.'),
  })

  const { nse, list, running } = state
  const busy = running !== null
  const unsaved = JSON.stringify(draft) !== JSON.stringify(draftFrom(state.config))

  return (
    <div data-page-flush className="flex min-w-0 flex-col">
      <PageHeader
        title="Intraday stocks"
        description="Choose which stocks to watch each trading day. No orders are placed from here yet."
        actions={
          running ? (
            <output className="text-text-2 flex items-center gap-2 text-sm">
              <Spinner />
              {RUNNING_WORDS[running]}
            </output>
          ) : null
        }
      />
      {state.settings_problem ? <Problem>{state.settings_problem}</Problem> : null}

      <Section
        title="NSE data"
        detail={nseDetail(state)}
        actions={
          nse.ready ? null : (
            <Button
              className={BAND_BUTTON}
              disabled={busy || load.isPending}
              onClick={() => load.mutate()}
            >
              Load NSE data
            </Button>
          )
        }
      >
        {nse.problem && !nse.ready && running !== 'load' ? <Problem>{nse.problem}</Problem> : null}
      </Section>

      <Section
        title="Filters"
        detail="A stock must pass every filter that is on. Stocks up on the day are listed to buy, stocks down to sell. A stock with a split or bonus in the last 30 trading days is left out, because its older prices do not compare."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <label className="flex items-center gap-2 pr-2 text-sm">
              <Switch
                checked={state.enabled}
                disabled={save.isPending}
                onCheckedChange={(next) => save.mutate(next)}
              />
              Run every trading day
            </label>
            <Button
              variant="outline"
              className={BAND_BUTTON}
              disabled={!nse.ready || tryFilters.isPending}
              onClick={() => tryFilters.mutate()}
            >
              Try on the last trading day
            </Button>
            <Button
              className={BAND_BUTTON}
              disabled={!unsaved || save.isPending}
              onClick={() => save.mutate(state.enabled)}
            >
              Save filters
            </Button>
          </div>
        }
      >
        <FilterForm rules={state.filters} draft={draft} onChange={setDraft} />
      </Section>

      {trial ? (
        <Section
          title={`On ${dateOf(trial.trade_date)}`}
          detail={`${trial.stocks.length} of ${trial.checked} stocks passed at the day's close. A live scan uses prices at the time it runs, so its list differs.`}
          actions={
            <Button variant="outline" className={BAND_BUTTON} onClick={() => setTrial(null)}>
              Close
            </Button>
          }
        >
          {trial.stocks.length > 0 ? (
            <StockTable stocks={trial.stocks} label="Stocks that passed on the last trading day" />
          ) : null}
        </Section>
      ) : null}

      <Section
        title="Today's stocks"
        detail={listDetail(state)}
        actions={
          <Button
            variant="outline"
            className={BAND_BUTTON}
            disabled={busy || scan.isPending || !nse.ready || !state.trading_day || unsaved}
            onClick={() => scan.mutate()}
          >
            Scan now
          </Button>
        }
      >
        {list?.problem ? <Problem>{list.problem}</Problem> : null}
        {list && list.stocks.length > 0 ? (
          <StockTable
            stocks={list.stocks}
            label="Today's stocks"
            isMuted={(stock) => stock.removed}
            added={(stock) => timeOf(stock.joined_at)}
            action={(stock) => (
              <Button
                variant="outline"
                className={BAND_BUTTON}
                aria-label={`${stock.removed ? 'Put back' : 'Remove'} ${stock.symbol}`}
                disabled={setRemoved.isPending}
                onClick={() => setRemoved.mutate(stock)}
              >
                {stock.removed ? 'Put back' : 'Remove'}
              </Button>
            )}
          />
        ) : (
          <EmptyState
            icon={ListFilter}
            title={list?.scanned_at ? 'No stock passed your filters today' : 'No list yet today'}
          />
        )}
      </Section>
    </div>
  )
}

export default function StockTrading() {
  const query = useQuery({
    queryKey: STOCK_TRADING_KEY,
    queryFn: stockTradingApi.state,
    refetchInterval: ({ state }) => (state.data?.running ? BUSY_MS : IDLE_MS),
  })

  if (query.isError && !query.data) {
    return (
      <div data-page-flush>
        <PageHeader title="Intraday stocks" />
        <Problem>
          {wordsOf(query.error, 'Stock Trading could not be loaded. Reload the page.')}
        </Problem>
      </div>
    )
  }
  if (!query.data) {
    return (
      <div data-page-flush>
        <PageHeader title="Intraday stocks" />
        <div className="text-text-2 flex items-center justify-center gap-2 py-24 text-sm">
          <Spinner />
          Loading your filters
        </div>
      </div>
    )
  }
  return <StockTradingDesk state={query.data} />
}
