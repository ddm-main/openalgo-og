import { useQueries, useQuery } from '@tanstack/react-query'
import { ArrowLeft, CirclePlay } from 'lucide-react'
import { useState } from 'react'
import { useSearchParams } from 'react-router'
import { type Desk, deskKey, tradeDeskApi } from '@/api/trade-desk'
import {
  RECORDS_KEY,
  type SetupKind,
  type SetupRecord,
  setupsKey,
  tradeSetupsApi,
} from '@/api/trade-setups'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { STOCK_KINDS } from '@/components/stock-trading/holds'
import { Loading, Problem } from '@/components/stock-trading/Section'
import { StockSettings } from '@/components/stock-trading/StockSettings'
import { DeskSettingsPanel } from '@/components/trade-desk/DeskSettingsPanel'
import { PastDays } from '@/components/trade-desk/PastDays'
import { StartSetup } from '@/components/trade-desk/StartSetup'
import { StopStrategy } from '@/components/trade-desk/StopStrategy'
import { Improvements } from '@/components/trade-setups/Improvements'
import { NewStrategy } from '@/components/trade-setups/NewStrategy'
import { QuickChange } from '@/components/trade-setups/QuickChange'
import { StrategyResults } from '@/components/trade-setups/StrategyResults'
import { StrategySettings } from '@/components/trade-setups/StrategySettings'
import { Running, type Strategy, StrategyTable } from '@/components/trade-setups/StrategyTable'
import { StrategyTests } from '@/components/trade-setups/StrategyTests'
import { isChanged, type StrategyDraft } from '@/components/trade-setups/setupDraft'
import { HOLDS, holdOf } from '@/components/trade-setups/strategyHold'
import { Button } from '@/components/ui/button'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { INSET, RULE_LINE } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { showToast } from '@/utils/toast'

/** Sandbox and Live results move while a strategy runs. */
const LOOK_AGAIN_MS = 30_000

const KINDS: Record<'stock' | 'option', SetupKind[]> = { stock: STOCK_KINDS, option: ['option'] }

const TABS = [
  { value: 'results', label: 'Results' },
  { value: 'settings', label: 'Settings' },
  { value: 'improve', label: 'Improve' },
  { value: 'tests', label: 'Tests' },
]

/** Everything about one strategy, a tab for each. */
function OneStrategy({
  strategy: { kind, setup, settings },
  strategies,
  desk,
  record,
  draft,
  tab,
  onTab,
  onDraft,
  onOpen,
  onStart,
}: {
  strategy: Strategy
  strategies: Strategy[]
  desk: Desk
  record: SetupRecord | undefined
  draft: StrategyDraft
  tab: string
  onTab: (tab: string) => void
  onDraft: (draft: StrategyDraft | null) => void
  /** Another strategy's settings, or null for the list of them. */
  onOpen: (id: number | null) => void
  onStart: () => void
}) {
  const runs = desk.runs.filter((run) => run.setup_id === setup.id)
  return (
    <>
      <div
        className={cn(
          'flex flex-wrap items-center gap-x-4 gap-y-2 border-b py-3',
          RULE_LINE,
          INSET
        )}
      >
        <Button
          variant="outline"
          className={BAND_BUTTON}
          aria-label="All strategies"
          onClick={() => onOpen(null)}
        >
          <ArrowLeft aria-hidden />
        </Button>
        <div className="min-w-0 flex-1 basis-48">
          <h1 className="text-base leading-6 font-semibold">{setup.name}</h1>
          <p className="text-text-2 text-sm">
            {HOLDS[holdOf(kind, setup.config)]}
            {setup.hidden ? '. Hidden' : null}
          </p>
        </div>
        <Running runs={runs} />
        {runs.map((run) => (
          <StopStrategy key={run.id} run={run} named={runs.length > 1} />
        ))}
        {runs.length < 2 ? (
          <Button
            variant={runs.length === 0 ? 'default' : 'outline'}
            className={BAND_BUTTON}
            onClick={onStart}
          >
            <CirclePlay aria-hidden />
            {runs.length === 0
              ? 'Start'
              : `Start in ${runs[0].mode === 'live' ? 'Sandbox' : 'Live'}`}
          </Button>
        ) : null}
      </div>
      <Tabs value={tab} onValueChange={onTab} className="gap-0">
        <div className={cn('overflow-x-auto pt-1', INSET)}>
          <TabsList className="border-b-0">
            {TABS.map(({ value, label }) => (
              <TabsTrigger key={value} value={value}>
                {label}
              </TabsTrigger>
            ))}
          </TabsList>
        </div>
        <div className={cn('border-t', RULE_LINE)}>
          <TabsContent value="results">
            <StrategyResults setup={setup} kind={kind} record={record} />
          </TabsContent>
          <TabsContent value="settings">
            <StrategySettings
              kind={kind}
              setup={setup}
              setups={strategies.flatMap((each) => (each.kind === kind ? [each.setup] : []))}
              settings={settings}
              draft={draft}
              onDraft={onDraft}
              running={runs.length > 0}
              onChosen={onOpen}
            />
          </TabsContent>
          <TabsContent value="improve">
            <Improvements
              setup={setup}
              kind={kind}
              onUse={(config) => {
                onDraft({ name: setup.name, config })
                onTab('settings')
                showToast.success('The change is in the form. Press Save to use it.')
              }}
            />
          </TabsContent>
          <TabsContent value="tests">
            <StrategyTests setup={setup} kind={kind} />
          </TabsContent>
        </div>
      </Tabs>
    </>
  )
}

/** Saved strategies: start and stop them, see what each made, and open one to change it. */
export default function Strategies({ section }: { section: 'stock' | 'option' }) {
  const kinds = KINDS[section]
  // In the address, so a strategy's own page can be opened again and Back leaves it.
  const [params, setParams] = useSearchParams()
  const [starting, setStarting] = useState<number | null>(Number(params.get('start')) || null)
  const [showHidden, setShowHidden] = useState(false)
  // Kept by strategy, so looking at another one loses nothing.
  const [drafts, setDrafts] = useState<Record<number, StrategyDraft | null>>({})
  const saved = useQueries({
    queries: kinds.map((kind) => ({
      queryKey: setupsKey(kind),
      queryFn: () => tradeSetupsApi.setups(kind),
    })),
  })
  const made = useQueries({
    queries: kinds.map((kind) => ({
      queryKey: [...RECORDS_KEY, kind],
      queryFn: () => tradeSetupsApi.records(kind),
      refetchInterval: LOOK_AGAIN_MS,
    })),
  })
  const desk = useQuery({
    queryKey: deskKey(kinds),
    queryFn: () => tradeDeskApi.desk(kinds),
    refetchInterval: LOOK_AGAIN_MS,
  })
  const strategies: Strategy[] = saved.flatMap(({ data }, at) =>
    data ? data.setups.map((setup) => ({ kind: kinds[at], setup, settings: data.settings })) : []
  )
  const records = made.every(({ data }) => data)
    ? (Object.assign({}, ...made.map(({ data }) => data)) as Record<string, SetupRecord>)
    : undefined
  const error = saved.find((each) => each.error)?.error ?? desk.error
  if (!desk.data || saved.some(({ data }) => !data)) {
    return (
      <div data-page-flush>
        <h1 className="sr-only">Strategies</h1>
        {error ? (
          <Problem>
            {wordsOf(error, 'Your strategies could not be loaded. Reload the page.')}
          </Problem>
        ) : (
          <Loading>Loading your strategies</Loading>
        )}
      </div>
    )
  }

  const draftOf = ({ setup }: Strategy): StrategyDraft =>
    drafts[setup.id] ?? { name: setup.name, config: setup.config }
  const open = (id: number | null, tab = 'settings') =>
    setParams(id === null ? {} : { strategy: String(id), tab })
  const chosen = strategies.find(({ setup }) => String(setup.id) === params.get('strategy'))
  const running = new Set(desk.data.runs.map((run) => run.setup_id))
  const isListed = ({ setup }: Strategy) => !setup.hidden || running.has(setup.id)
  const unsaved = new Set(
    strategies.flatMap((each) => (isChanged(each.setup, draftOf(each)) ? [each.setup.id] : []))
  )
  const hidden = strategies.filter((each) => !isListed(each)).length
  const recordsError = made.find((each) => each.error)?.error
  const asked = strategies.find(({ setup }) => setup.id === starting)
  return (
    <div data-page-flush className="flex min-w-0 flex-col">
      {error || recordsError ? (
        <Problem>
          What you see may be old, because the last update failed. OpenAlgo keeps managing your
          trades while it runs.
        </Problem>
      ) : null}
      {chosen ? (
        <OneStrategy
          key={chosen.setup.id}
          strategy={chosen}
          strategies={strategies}
          desk={desk.data}
          record={records?.[chosen.setup.id]}
          draft={draftOf(chosen)}
          tab={TABS.find(({ value }) => value === params.get('tab'))?.value ?? 'results'}
          onTab={(tab) => setParams({ strategy: String(chosen.setup.id), tab }, { replace: true })}
          onDraft={(draft) => setDrafts((all) => ({ ...all, [chosen.setup.id]: draft }))}
          onOpen={open}
          onStart={() => setStarting(chosen.setup.id)}
        />
      ) : (
        <>
          {/* The top bar shows the page's name; this is its heading for a screen reader. */}
          <h1 className="sr-only">Strategies</h1>
          <div
            className={cn(
              'flex flex-wrap items-center justify-end gap-2 border-b py-3',
              RULE_LINE,
              INSET
            )}
          >
            {hidden > 0 ? (
              <Button
                variant="outline"
                className={cn(BAND_BUTTON, 'mr-auto')}
                aria-pressed={showHidden}
                onClick={() => setShowHidden(!showHidden)}
              >
                {showHidden ? 'Leave out hidden' : `Show hidden (${hidden})`}
              </Button>
            ) : null}
            {section === 'stock' ? <StockSettings /> : <DeskSettingsPanel />}
            <QuickChange strategies={strategies.filter(isListed)} unsaved={unsaved} />
            <NewStrategy strategies={strategies} onAdded={open} />
          </div>
          <StrategyTable
            strategies={showHidden ? strategies : strategies.filter(isListed)}
            runs={desk.data.runs}
            records={records}
            unsaved={unsaved}
            onOpen={(id) => open(id, 'results')}
            onStart={setStarting}
          />
          <PastDays kinds={kinds} />
        </>
      )}
      {asked ? (
        <StartSetup
          desk={desk.data}
          section={section}
          first={asked.setup.id}
          // One that runs in one mode is started in the other.
          firstMode={
            desk.data.runs.some((run) => run.setup_id === asked.setup.id && run.mode === 'sandbox')
              ? 'live'
              : 'sandbox'
          }
          onClose={() => setStarting(null)}
        />
      ) : null}
    </div>
  )
}
