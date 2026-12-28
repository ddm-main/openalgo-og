import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { SlidersHorizontal } from 'lucide-react'
import { useState } from 'react'
import { flushSync } from 'react-dom'
import {
  STOCK_TRADING_KEY,
  type StockTradingState,
  stockTradingApi,
  type TrialResult,
} from '@/api/stock-trading'
import { type Desk, deskKey, tradeDeskApi } from '@/api/trade-desk'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { DeskSettingsForm } from '@/components/trade-desk/DeskSettings'
import { StockOverrides } from '@/components/trade-desk/StockOverrides'
import { Button } from '@/components/ui/button'
import { Segmented } from '@/components/ui/segmented'
import { Switch } from '@/components/ui/switch'
import { INSET, RULE_LINE } from '@/lib/classes'
import { fieldOf, wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { showToast } from '@/utils/toast'
import { CompanyFigures } from './CompanyFigures'
import { fullDayText } from './dates'
import { FilterForm } from './FilterForm'
import { ProblemLine } from './FormParts'
import { configsFrom, draftsFrom, type FilterDrafts, wrongFilters } from './filterDraft'
import { STOCK_KINDS } from './holds'
import { goToField, type Problem, Problems } from './problems'
import { Section } from './Section'
import { SidePanel } from './SidePanel'
import { StockTable } from './StockTable'
import { useStockJobs } from './useStockJobs'

const PARTS = [
  { value: 'stocks', label: 'Stocks' },
  { value: 'money', label: 'Money and limits' },
  { value: 'data', label: 'Data' },
] as const
type Part = (typeof PARTS)[number]['value']

/** Whether every figure the filters need is here. */
export const hasFigures = ({ nse, configs }: StockTradingState): boolean =>
  nse.ready && (nse.delivery_ready || !configs.stock.filters.delivery?.on)

function nseDetail(state: StockTradingState): string {
  const { nse, running } = state
  if (nse.ready && !hasFigures(state)) {
    return 'The Delivery percentage filter is on, and its figures are not loaded yet.'
  }
  if (nse.ready && nse.latest) return `Loaded to ${fullDayText(nse.latest)}.`
  const held = `${nse.days} of ${nse.days_needed} trading days loaded.`
  return running === 'load' ? `Downloading from NSE. ${held}` : `${held} Filters need all of them.`
}

/** Where the filters' figures come from. */
function DataPart({ state }: { state: StockTradingState }) {
  const { load } = useStockJobs()
  return (
    <>
      <Section
        title="NSE data"
        detail={nseDetail(state)}
        actions={
          hasFigures(state) ? null : (
            <Button
              variant="outline"
              className={BAND_BUTTON}
              disabled={state.running !== null || load.isPending}
              onClick={() => load.mutate()}
            >
              Load NSE data
            </Button>
          )
        }
      />
      <CompanyFigures file={state.company_file} />
    </>
  )
}

function Panel({ state, desk }: { state: StockTradingState; desk: Desk | undefined }) {
  const queryClient = useQueryClient()
  const [part, setPart] = useState<Part>('stocks')
  // Kept here, so what was typed is still there when the panel is opened again.
  const [drafts, setDrafts] = useState<FilterDrafts>(() => draftsFrom(state.configs))
  const [trial, setTrial] = useState<TrialResult | null>(null)
  /** What the server refused last. It stands until something is changed. */
  const [refused, setRefused] = useState<Problem | null>(null)
  const numbers = wrongFilters(drafts, state.filters)
  const problems = numbers.length > 0 ? numbers : refused ? [refused] : []
  const failed = (fallback: string) => (error: unknown) => {
    const field = fieldOf(error)
    if (!field) return showToast.error(wordsOf(error, fallback))
    flushSync(() => setRefused({ field, words: wordsOf(error, fallback) }))
    goToField(field)
  }
  /** Whether every number can be sent; if not, goes to the first wrong one. */
  const isReady = (): boolean => {
    const [first] = numbers
    if (first?.field) goToField(first.field)
    return numbers.length === 0
  }

  const save = useMutation({
    mutationFn: (enabled: boolean) => {
      const configs = configsFrom(drafts)
      if (!configs) throw new Error('Fill in every number before saving.')
      return stockTradingApi.save(configs, enabled)
    },
    onSuccess: () => {
      showToast.success('Filters saved.')
      return queryClient.invalidateQueries({ queryKey: STOCK_TRADING_KEY })
    },
    onError: failed('The filters could not be saved. Try again.'),
  })
  // react-doctor-disable-next-line react-doctor/query-mutation-missing-invalidation -- /api/try only reads NSE figures and stores nothing, so no query goes stale
  const tryFilters = useMutation({
    mutationFn: () => {
      const configs = configsFrom(drafts)
      if (!configs) throw new Error('Fill in every number before trying the filters.')
      return stockTradingApi.tryFilters(configs)
    },
    onSuccess: setTrial,
    onError: failed('The filters could not be tried. Try again.'),
  })
  const unsaved = JSON.stringify(drafts) !== JSON.stringify(draftsFrom(state.configs))

  return (
    <SidePanel
      title="Settings"
      detail={
        unsaved
          ? 'You have changes to the filters that are not saved.'
          : 'These hold for every stock strategy.'
      }
      trigger={
        <Button variant="outline" className={BAND_BUTTON}>
          <SlidersHorizontal aria-hidden />
          Settings
        </Button>
      }
      onOpenChange={(open) => !open && setTrial(null)}
      footer={
        part === 'stocks' ? (
          <>
            <ProblemLine problems={problems} onShow={goToField} />
            <Button
              variant="outline"
              className={BAND_BUTTON}
              disabled={!state.nse.ready || tryFilters.isPending}
              onClick={() => isReady() && tryFilters.mutate()}
            >
              Try on the last trading day
            </Button>
            <Button
              className={BAND_BUTTON}
              disabled={!unsaved || save.isPending}
              onClick={() => isReady() && save.mutate(state.enabled)}
            >
              Save filters
            </Button>
          </>
        ) : null
      }
    >
      <div className={cn('border-b py-3', RULE_LINE, INSET)}>
        <Segmented
          aria-label="Settings for"
          className="inline-flex"
          value={part}
          options={[...PARTS]}
          onValueChange={(value) =>
            setPart(PARTS.find((each) => each.value === value)?.value ?? part)
          }
        />
      </div>
      {part === 'stocks' ? (
        <>
          <Section
            title="Find stocks every trading day"
            detail="Keep this computer on with its lid open, and log in to your broker before the scan time. A stock that no longer passes is taken off, unless you have traded it."
            actions={
              <Switch
                aria-label="Find stocks every trading day"
                checked={state.enabled}
                disabled={save.isPending}
                onCheckedChange={(next) => isReady() && save.mutate(next)}
              />
            }
          />
          <Problems.Provider value={problems}>
            <FilterForm
              rules={state.filters}
              saved={state.configs}
              drafts={drafts}
              onChange={(next) => {
                setRefused(null)
                setDrafts(next)
              }}
            />
          </Problems.Provider>
          {trial ? (
            <Section
              title={`On ${fullDayText(trial.trade_date)}`}
              detail={`${trial.stocks.length} of ${trial.checked} stocks passed at the day's close. A live scan uses the prices of its own time.`}
            >
              {trial.stocks.length > 0 ? (
                <StockTable
                  stocks={trial.stocks}
                  label="Stocks that passed on the last trading day"
                />
              ) : null}
            </Section>
          ) : null}
        </>
      ) : null}
      {part === 'money' && desk ? (
        <>
          <DeskSettingsForm key={JSON.stringify(desk.settings)} saved={desk.settings} />
          <StockOverrides overrides={desk.overrides} />
        </>
      ) : null}
      {part === 'data' ? <DataPart state={state} /> : null}
    </SidePanel>
  )
}

/** The one button behind which every setting of the section is: stocks, money and limits, data. */
export function StockSettings() {
  const state = useQuery({ queryKey: STOCK_TRADING_KEY, queryFn: stockTradingApi.state })
  const desk = useQuery({
    queryKey: deskKey(STOCK_KINDS),
    queryFn: () => tradeDeskApi.desk(STOCK_KINDS),
  })
  return state.data ? <Panel state={state.data} desk={desk.data} /> : null
}
