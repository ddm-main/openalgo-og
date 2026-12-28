import { useQuery } from '@tanstack/react-query'
import { CirclePlay, SlidersHorizontal } from 'lucide-react'
import { useState } from 'react'
import { useSearchParams } from 'react-router'
import { type Desk, deskKey, tradeDeskApi } from '@/api/trade-desk'
import type { SetupKind } from '@/api/trade-setups'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { type BandFigure, FigureBand, Money } from '@/components/stock-trading/FigureBand'
import { Loading, Problem } from '@/components/stock-trading/Section'
import { SidePanel } from '@/components/stock-trading/SidePanel'
import { DeskEvents } from '@/components/trade-desk/DeskEvents'
import { DeskSettingsForm } from '@/components/trade-desk/DeskSettings'
import { ClosedTrades, OpenTrades } from '@/components/trade-desk/DeskTrades'
import { MorningReview } from '@/components/trade-desk/MorningReview'
import { NotRunning } from '@/components/trade-desk/NotRunning'
import { PastDays } from '@/components/trade-desk/PastDays'
import { RunningSetups } from '@/components/trade-desk/RunningSetups'
import { StartSetup } from '@/components/trade-desk/StartSetup'
import { StockOverrides } from '@/components/trade-desk/StockOverrides'
import { Button } from '@/components/ui/button'
import { EmptyState } from '@/components/ui/empty-state'
import { PageHeader } from '@/components/ui/page-header'
import { wordsOf } from '@/lib/errorWords'

const TITLES = { stock: 'Run stock strategies', option: 'Run option strategies' }
/** Prices and trades move while a strategy runs; without one the page only looks now and then. */
const RUNNING_MS = 3_000
const IDLE_MS = 30_000

const KINDS: Record<'stock' | 'option', SetupKind[]> = {
  stock: ['stock', 'swing'],
  option: ['option'],
}

/** Practice money and real money are never added up together. */
function figuresOf({ runs, open }: Desk): BandFigure[] {
  const of = (mode: 'sandbox' | 'live') => runs.filter((run) => run.mode === mode)
  const total = (mode: 'sandbox' | 'live') => of(mode).reduce((sum, run) => sum + run.money, 0)
  const figures: BandFigure[] = [
    { label: 'Running', value: runs.length },
    { label: 'Open trades', value: open.length },
    { label: 'Trades today', value: runs.reduce((sum, run) => sum + run.trades, 0) },
    {
      label: 'Sandbox today',
      value: <Money value={of('sandbox').length ? total('sandbox') : null} />,
    },
  ]
  if (of('live').length)
    figures.push({ label: 'Live today', value: <Money value={total('live')} /> })
  return figures
}

/** Start and stop strategies, and watch their trades. */
export default function RunStrategies({ section }: { section: 'stock' | 'option' }) {
  const kinds = KINDS[section]
  const [params] = useSearchParams()
  const first = Number(params.get('start')) || null
  /** The strategy to start, or null for the first of the list. Undefined while the panel is closed. */
  const [starting, setStarting] = useState<number | null | undefined>(first ?? undefined)
  const query = useQuery({
    queryKey: deskKey(kinds),
    queryFn: () => tradeDeskApi.desk(kinds),
    refetchInterval: ({ state }) =>
      state.data?.runs.length || state.data?.open.length ? RUNNING_MS : IDLE_MS,
  })
  const desk = query.data
  if (!desk) {
    return (
      <div data-page-flush>
        <PageHeader title={TITLES[section]} />
        {query.isError ? (
          <Problem>{wordsOf(query.error, 'The page could not be loaded. Reload it.')}</Problem>
        ) : (
          <Loading>Loading your strategies</Loading>
        )}
      </div>
    )
  }
  const running = new Set(desk.runs.map((run) => run.setup_id))
  const idle = desk.setups.filter((setup) => !running.has(setup.id))
  return (
    <div data-page-flush className="flex min-w-0 flex-col">
      <PageHeader
        title={TITLES[section]}
        actions={
          <>
            <SidePanel
              title="Settings"
              detail="These hold for every running strategy, stocks and options."
              trigger={
                <Button variant="outline" className={BAND_BUTTON}>
                  <SlidersHorizontal aria-hidden />
                  <span className="max-sm:sr-only">Settings</span>
                </Button>
              }
            >
              <DeskSettingsForm key={JSON.stringify(desk.settings)} saved={desk.settings} />
              {section === 'stock' ? <StockOverrides overrides={desk.overrides} /> : null}
            </SidePanel>
            <Button
              className={BAND_BUTTON}
              disabled={desk.setups.length === 0}
              onClick={() => setStarting(null)}
            >
              <CirclePlay aria-hidden />
              Start a strategy
            </Button>
          </>
        }
      />
      {query.isError ? (
        <Problem>
          What you see may be old, because the last update failed. OpenAlgo keeps managing your
          trades while it runs.
        </Problem>
      ) : null}
      {starting !== undefined && desk.setups.length > 0 ? (
        <StartSetup
          desk={desk}
          section={section}
          first={starting}
          onClose={() => setStarting(undefined)}
        />
      ) : null}
      <FigureBand label="Today" figures={figuresOf(desk)} />
      {desk.runs.length > 0 ? (
        <RunningSetups runs={desk.runs} />
      ) : (
        <EmptyState
          icon={CirclePlay}
          title="Nothing is running"
          description="Start a strategy in Sandbox to see how it trades live prices with practice money."
        />
      )}
      {idle.length > 0 ? <NotRunning setups={idle} onStart={setStarting} /> : null}
      {desk.open.length > 0 ? <OpenTrades trades={desk.open} /> : null}
      {desk.closed.length > 0 ? <ClosedTrades trades={desk.closed} /> : null}
      <PastDays kinds={kinds} />
      <MorningReview />
      {desk.events.length > 0 ? <DeskEvents events={desk.events} /> : null}
    </div>
  )
}
