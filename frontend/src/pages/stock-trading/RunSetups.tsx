import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import { deskKey, tradeDeskApi } from '@/api/trade-desk'
import type { SetupKind } from '@/api/trade-setups'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { Loading, Problem } from '@/components/stock-trading/Section'
import { DeskEvents } from '@/components/trade-desk/DeskEvents'
import { DeskSettingsForm } from '@/components/trade-desk/DeskSettings'
import { ClosedTrades, OpenTrades } from '@/components/trade-desk/DeskTrades'
import { MorningReview } from '@/components/trade-desk/MorningReview'
import { RunningSetups } from '@/components/trade-desk/RunningSetups'
import { StartSetup } from '@/components/trade-desk/StartSetup'
import { StockOverrides } from '@/components/trade-desk/StockOverrides'
import { Button } from '@/components/ui/button'
import { PageHeader } from '@/components/ui/page-header'
import { INSET, RULE_LINE } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'

const TITLE = 'Run setups'
/** Prices and trades move while a setup runs; without one the page only looks now and then. */
const RUNNING_MS = 3_000
const IDLE_MS = 30_000

const KINDS: Record<'stock' | 'option', SetupKind[]> = {
  stock: ['stock', 'swing'],
  option: ['option'],
}

/** Start and stop setups, and watch their trades. */
export default function RunSetups({ section }: { section: 'stock' | 'option' }) {
  const kinds = KINDS[section]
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
        <PageHeader title={TITLE} />
        {query.isError ? (
          <Problem>{wordsOf(query.error, 'The page could not be loaded. Reload it.')}</Problem>
        ) : (
          <Loading>Loading your setups</Loading>
        )}
      </div>
    )
  }
  return (
    <div data-page-flush className="flex min-w-0 flex-col">
      <PageHeader
        title={TITLE}
        description={
          section === 'stock'
            ? 'A running setup buys and sells stocks by itself, in Sandbox until you allow Live.'
            : 'A running setup buys options by itself, in Sandbox until you allow Live.'
        }
      />
      <div className={cn('flex flex-wrap gap-2 border-b py-3', RULE_LINE, INSET)}>
        <Button asChild variant="outline" className={BAND_BUTTON}>
          <Link to={section === 'stock' ? '/stock-trading/setups' : '/option-trading/setups'}>
            Change setups
          </Link>
        </Button>
      </div>
      {query.isError ? (
        <Problem>
          What you see may be old, because the last update failed. OpenAlgo keeps managing your
          trades while it runs.
        </Problem>
      ) : null}
      {desk.setups.length > 0 ? (
        <StartSetup desk={desk} section={section} />
      ) : (
        <Problem>You have no saved setups yet. Open Change setups first.</Problem>
      )}
      {desk.runs.length > 0 ? <RunningSetups runs={desk.runs} /> : null}
      {desk.open.length > 0 ? <OpenTrades trades={desk.open} /> : null}
      {desk.closed.length > 0 ? <ClosedTrades trades={desk.closed} /> : null}
      {desk.events.length > 0 ? <DeskEvents events={desk.events} /> : null}
      <MorningReview />
      {section === 'stock' ? <StockOverrides overrides={desk.overrides} /> : null}
      <DeskSettingsForm key={JSON.stringify(desk.settings)} saved={desk.settings} />
    </div>
  )
}
