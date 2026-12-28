import { useQuery } from '@tanstack/react-query'
import { ArrowLeft } from 'lucide-react'
import { useState } from 'react'
import { useSearchParams } from 'react-router'
import { RECORDS_KEY, type SetupKind, setupsKey, tradeSetupsApi } from '@/api/trade-setups'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { KindSwitch } from '@/components/stock-trading/KindSwitch'
import { Loading, Problem } from '@/components/stock-trading/Section'
import { ImproveStrategy } from '@/components/trade-setups/ImproveStrategy'
import { NewStrategy } from '@/components/trade-setups/NewStrategy'
import { StrategyPanel } from '@/components/trade-setups/StrategyPanel'
import { StrategyTable } from '@/components/trade-setups/StrategyTable'
import { isChanged, type StrategyDraft } from '@/components/trade-setups/setupDraft'
import { Button } from '@/components/ui/button'
import { PageHeader } from '@/components/ui/page-header'
import { INSET, RULE_LINE } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { showToast } from '@/utils/toast'

/** Sandbox and Live results move while a strategy runs. */
const RECORDS_MS = 30_000

/** Saved strategies with what each has made: intraday and swing for stocks, or options. */
export default function Strategies({ section }: { section: 'stock' | 'option' }) {
  // In the address, so a strategy's own page can be opened again and Back leaves it.
  const [params, setParams] = useSearchParams()
  const [stockKind, setStockKind] = useState<SetupKind>(
    params.get('kind') === 'swing' ? 'swing' : 'stock'
  )
  const [chosenId, setChosenId] = useState<number | null>(null)
  // Kept by strategy, so closing the panel or changing kind loses nothing.
  const [drafts, setDrafts] = useState<Record<number, StrategyDraft | null>>({})
  const kind = section === 'option' ? 'option' : stockKind
  const query = useQuery({ queryKey: setupsKey(kind), queryFn: () => tradeSetupsApi.setups(kind) })
  const records = useQuery({
    queryKey: [...RECORDS_KEY, kind],
    queryFn: () => tradeSetupsApi.records(kind),
    refetchInterval: RECORDS_MS,
  })
  const setup = query.data?.setups.find((item) => item.id === chosenId)
  const improving = query.data?.setups.find((item) => String(item.id) === params.get('improve'))
  if (query.data && improving) {
    return (
      <div data-page-flush className="flex min-w-0 flex-col">
        <PageHeader
          title={improving.name}
          actions={
            <Button variant="outline" className={BAND_BUTTON} onClick={() => setParams({})}>
              <ArrowLeft aria-hidden />
              All strategies
            </Button>
          }
        />
        <ImproveStrategy
          key={improving.id}
          setup={improving}
          kind={kind}
          record={records.data?.[improving.id]}
          onUse={(config) => {
            setDrafts((all) => ({ ...all, [improving.id]: { name: improving.name, config } }))
            setChosenId(improving.id)
            setParams({})
            showToast.success('The change is in the form. Press Save to use it.')
          }}
        />
      </div>
    )
  }
  return (
    <div data-page-flush className="flex min-w-0 flex-col">
      <PageHeader
        title={section === 'option' ? 'Option strategies' : 'Stock strategies'}
        actions={
          query.data ? (
            <NewStrategy
              key={kind}
              kind={kind}
              setups={query.data.setups}
              settings={query.data.settings}
              onAdded={setChosenId}
            />
          ) : null
        }
      />
      {section === 'stock' ? (
        <div className={cn('border-b py-3', RULE_LINE, INSET)}>
          <KindSwitch
            kind={kind}
            onKind={(next) => {
              setChosenId(null)
              setStockKind(next)
            }}
          />
        </div>
      ) : null}
      {records.isError ? (
        <Problem>
          {wordsOf(records.error, 'The results could not be loaded. Reload the page.')}
        </Problem>
      ) : null}
      {query.data ? (
        <StrategyTable
          kind={kind}
          setups={query.data.setups}
          settings={query.data.settings}
          records={records.data}
          unsaved={
            new Set(
              query.data.setups.flatMap((item) => {
                const draft = drafts[item.id]
                return draft && isChanged(item, draft) ? [item.id] : []
              })
            )
          }
          onConfigure={setChosenId}
          onImprove={(id) => setParams({ improve: String(id), kind })}
        />
      ) : query.isError ? (
        <Problem>
          {wordsOf(query.error, 'Your strategies could not be loaded. Reload the page.')}
        </Problem>
      ) : (
        <Loading>Loading your strategies</Loading>
      )}
      {query.data && setup ? (
        <StrategyPanel
          key={setup.id}
          kind={kind}
          setup={setup}
          setups={query.data.setups}
          settings={query.data.settings}
          draft={drafts[setup.id] ?? { name: setup.name, config: setup.config }}
          onDraft={(draft) => setDrafts((all) => ({ ...all, [setup.id]: draft }))}
          running={records.data && (records.data[setup.id]?.running ?? []).length > 0}
          onChosen={setChosenId}
        />
      ) : null}
    </div>
  )
}
