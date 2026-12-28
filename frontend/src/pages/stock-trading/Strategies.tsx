import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { RECORDS_KEY, type SetupKind, setupsKey, tradeSetupsApi } from '@/api/trade-setups'
import { KindSwitch } from '@/components/stock-trading/KindSwitch'
import { Loading, Problem } from '@/components/stock-trading/Section'
import { NewStrategy } from '@/components/trade-setups/NewStrategy'
import { StrategyPanel } from '@/components/trade-setups/StrategyPanel'
import { StrategyTable } from '@/components/trade-setups/StrategyTable'
import { isChanged, type StrategyDraft } from '@/components/trade-setups/setupDraft'
import { PageHeader } from '@/components/ui/page-header'
import { INSET, RULE_LINE } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'

/** Sandbox and Live results move while a strategy runs. */
const RECORDS_MS = 30_000

/** Saved strategies with what each has made: intraday and swing for stocks, or options. */
export default function Strategies({ section }: { section: 'stock' | 'option' }) {
  const [stockKind, setStockKind] = useState<SetupKind>('stock')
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
