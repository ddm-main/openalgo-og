import { useMutation, useQueryClient } from '@tanstack/react-query'
import { SlidersHorizontal } from 'lucide-react'
import { useState } from 'react'
import { flushSync } from 'react-dom'
import {
  type ListKind,
  STOCK_TRADING_KEY,
  type StockTradingState,
  stockTradingApi,
  type TrialResult,
} from '@/api/stock-trading'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { Button } from '@/components/ui/button'
import { Switch } from '@/components/ui/switch'
import { RULE_LINE } from '@/lib/classes'
import { fieldOf, wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { showToast } from '@/utils/toast'
import { CompanyFigures } from './CompanyFigures'
import { fullDayText } from './dates'
import { FilterForm } from './FilterForm'
import { ProblemLine } from './FormParts'
import { configFrom, draftFrom, type FilterDraft, wrongFilters } from './filterDraft'
import { LIST_WORDS } from './listWords'
import { goToField, type Problem, Problems } from './problems'
import { Section } from './Section'
import { SidePanel } from './SidePanel'
import { StockTable } from './StockTable'

function nseDetail({ nse, running, config }: StockTradingState): string {
  if (nse.ready && !nse.delivery_ready && config.filters.delivery?.on) {
    return 'The Delivery percentage filter is on, and its figures are not loaded yet.'
  }
  if (nse.ready && nse.latest) return `Loaded to ${fullDayText(nse.latest)}.`
  const held = `${nse.days} of ${nse.days_needed} trading days loaded.`
  return running === 'load' ? `Downloading from NSE. ${held}` : `${held} Filters need all of them.`
}

/** The button that opens every setting of the day's list: filters, times and the data behind them. */
export function FilterSheet({
  kind,
  state,
  loading,
  onLoad,
}: {
  kind: ListKind
  state: StockTradingState
  loading: boolean
  onLoad: () => void
}) {
  const queryClient = useQueryClient()
  // Kept here, so what was typed is still there when the panel is opened again.
  const [draft, setDraft] = useState<FilterDraft>(() => draftFrom(state.config))
  const [trial, setTrial] = useState<TrialResult | null>(null)
  /** What the server refused last. It stands until something is changed. */
  const [refused, setRefused] = useState<Problem | null>(null)
  const numbers = wrongFilters(draft, state.filters)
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
      const config = configFrom(draft)
      if (!config) throw new Error('Fill in every number before saving.')
      return stockTradingApi.save(kind, config, enabled)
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
      const config = configFrom(draft)
      if (!config) throw new Error('Fill in every number before trying the filters.')
      return stockTradingApi.tryFilters(kind, config)
    },
    onSuccess: setTrial,
    onError: failed('The filters could not be tried. Try again.'),
  })
  const unsaved = JSON.stringify(draft) !== JSON.stringify(draftFrom(state.config))
  const { nse } = state
  const words = LIST_WORDS[kind]

  return (
    <SidePanel
      title={words.configure}
      detail={
        unsaved
          ? 'You have changes that are not saved.'
          : 'A stock is listed when it passes every filter that is on.'
      }
      trigger={
        <Button variant="outline" className={BAND_BUTTON}>
          <SlidersHorizontal aria-hidden />
          Configure
        </Button>
      }
      onOpenChange={(open) => !open && setTrial(null)}
      footer={
        <>
          <ProblemLine problems={problems} onShow={goToField} />
          <Button
            variant="outline"
            className={BAND_BUTTON}
            disabled={!nse.ready || tryFilters.isPending}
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
      }
    >
      <Section
        title="Run every trading day"
        detail={words.daily}
        actions={
          <Switch
            aria-label="Run every trading day"
            checked={state.enabled}
            disabled={save.isPending}
            onCheckedChange={(next) => isReady() && save.mutate(next)}
          />
        }
      />
      <Problems.Provider value={problems}>
        <FilterForm
          kind={kind}
          rules={state.filters}
          saved={state.config}
          draft={draft}
          onChange={(next) => {
            setRefused(null)
            setDraft(next)
          }}
        />
      </Problems.Provider>
      {trial ? (
        <Section
          title={`On ${fullDayText(trial.trade_date)}`}
          detail={`${trial.stocks.length} of ${trial.checked} stocks passed at the day's close.${words.trial}`}
        >
          {trial.stocks.length > 0 ? (
            <StockTable stocks={trial.stocks} label="Stocks that passed on the last trading day" />
          ) : null}
        </Section>
      ) : null}
      <div className={cn('border-t', RULE_LINE)}>
        <Section
          title="NSE data"
          detail={nseDetail(state)}
          actions={
            nse.ready && (nse.delivery_ready || !state.config.filters.delivery?.on) ? null : (
              <Button variant="outline" className={BAND_BUTTON} disabled={loading} onClick={onLoad}>
                Load NSE data
              </Button>
            )
          }
        />
        <CompanyFigures file={state.company_file} />
      </div>
    </SidePanel>
  )
}
