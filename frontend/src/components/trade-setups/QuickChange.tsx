import { useMutation, useQueries, useQueryClient } from '@tanstack/react-query'
import { SquarePen } from 'lucide-react'
import { useState } from 'react'
import { RECORDS_KEY, SETUPS_KEY, tradeSetupsApi } from '@/api/trade-setups'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { SidePanel } from '@/components/stock-trading/SidePanel'
import { rupees } from '@/components/trade-desk/format'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { INSET, MICRO, RULE_LINE } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { showToast } from '@/utils/toast'
import { type Quick, quickly } from './quickValues'
import { FIELD } from './SettingField'
import { useSettled } from './SetupCost'
import type { Strategy } from './StrategyTable'
import { wrongNumbers } from './setupDraft'
import { changesOf } from './strategyChanges'

const FIELDS: { id: keyof Quick; label: string }[] = [
  { id: 'stop', label: 'Stop loss, %' },
  { id: 'target', label: 'Target, % (0 turns it off)' },
  { id: 'trail', label: 'Trailing stop, % behind (0 turns it off)' },
  { id: 'risk', label: 'Most to lose on a trade, rupees' },
  { id: 'trades', label: 'Most trades in a day' },
]
/** What one trade is worked out on, as in a strategy's own settings. */
const EXAMPLE = { stock: { price: 500, lot: 1 }, option: { price: 150, lot: 65 } }

function quickOf(typed: Partial<Record<keyof Quick, string>>): Quick {
  return Object.fromEntries(
    Object.entries(typed).flatMap(([id, text]) => (text.trim() ? [[id, Number(text)]] : []))
  )
}

/** Changes the values most often changed, in one strategy or in several at once. */
export function QuickChange({
  strategies,
  unsaved,
}: {
  strategies: Strategy[]
  /** Strategies with changes still open in their settings, which a save here would undo. */
  unsaved: ReadonlySet<number>
}) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button
        variant="outline"
        className={BAND_BUTTON}
        disabled={strategies.length === 0}
        onClick={() => setOpen(true)}
      >
        <SquarePen aria-hidden />
        Quick change
      </Button>
      {open ? (
        <QuickForm strategies={strategies} unsaved={unsaved} onClose={() => setOpen(false)} />
      ) : null}
    </>
  )
}

function QuickForm({
  strategies,
  unsaved,
  onClose,
}: {
  strategies: Strategy[]
  unsaved: ReadonlySet<number>
  onClose: () => void
}) {
  const queryClient = useQueryClient()
  const [chosen, setChosen] = useState<number[]>([])
  const [typed, setTyped] = useState<Partial<Record<keyof Quick, string>>>({})
  /** What was refused, by strategy. It stands until something is changed. */
  const [failed, setFailed] = useState<Record<number, string>>({})
  const quick = quickOf(typed)
  const next = strategies
    .filter(({ setup }) => chosen.includes(setup.id) && !unsaved.has(setup.id))
    .map((strategy) => {
      const { setup, settings } = strategy
      const config = quickly(setup.config, quick)
      return {
        ...strategy,
        config,
        changes: changesOf(settings, setup.config, config),
        wrong: wrongNumbers(config, settings)[0],
      }
    })
  const asked = useSettled(JSON.stringify(typed))
  const settled = asked === JSON.stringify(typed)
  const costs = useQueries({
    queries: next.map(({ kind, config, changes, wrong }) => {
      const { price, lot } = EXAMPLE[kind === 'option' ? 'option' : 'stock']
      return {
        queryKey: ['trade-setups', 'cost', kind, { config, price, lot }],
        queryFn: () => tradeSetupsApi.cost(kind, config, price, lot),
        enabled: settled && changes.length > 0 && !wrong,
        retry: false,
      }
    }),
  })
  const changed = next.filter(({ changes }) => changes.length > 0)
  const ready = changed.length > 0 && changed.every(({ wrong }) => !wrong)

  const save = useMutation({
    mutationFn: async () => {
      const refused: Record<number, string> = {}
      for (const { setup, config } of changed) {
        try {
          await tradeSetupsApi.change(setup.id, setup.name, config)
        } catch (error) {
          refused[setup.id] = wordsOf(error, 'It could not be saved. Try again.')
        }
      }
      return refused
    },
    onSuccess: async (refused) => {
      const count = changed.length - Object.keys(refused).length
      await queryClient.invalidateQueries({ queryKey: SETUPS_KEY })
      await queryClient.invalidateQueries({ queryKey: RECORDS_KEY })
      setFailed(refused)
      if (count > 0) {
        showToast.success(
          `${count} ${count === 1 ? 'strategy' : 'strategies'} changed. New trades use it from the next candle.`
        )
      }
      if (count === changed.length) onClose()
    },
  })
  const toggle = (id: number, on: boolean) => {
    setFailed({})
    setChosen((now) => (on ? [...now, id] : now.filter((each) => each !== id)))
  }

  return (
    <SidePanel
      open
      onOpenChange={(open) => !open && onClose()}
      title="Quick change"
      detail="An empty field stays as it is in each strategy. Trades already open keep their own stop loss."
      footer={
        <Button
          className={BAND_BUTTON}
          disabled={!ready || save.isPending}
          onClick={() => save.mutate()}
        >
          {save.isPending ? 'Saving' : 'Save'}
        </Button>
      }
    >
      <fieldset className={cn('flex flex-col gap-1 py-3', INSET)} disabled={save.isPending}>
        <legend className={cn(MICRO, 'float-left mb-1 w-full')}>Strategies</legend>
        {strategies.map(({ setup }) => (
          <label key={setup.id} className="flex min-h-8 items-center gap-2 text-sm">
            <Checkbox
              checked={chosen.includes(setup.id) && !unsaved.has(setup.id)}
              disabled={unsaved.has(setup.id)}
              onCheckedChange={(on) => toggle(setup.id, on === true)}
            />
            {setup.name}
            {unsaved.has(setup.id) ? (
              <span className="text-text-2">Save its open changes first</span>
            ) : null}
          </label>
        ))}
      </fieldset>
      <fieldset
        className={cn('flex flex-wrap gap-4 border-t py-3', RULE_LINE, INSET)}
        disabled={save.isPending}
      >
        <legend className="sr-only">New values</legend>
        {FIELDS.map(({ id, label }) => (
          <label key={id} className="flex flex-col gap-1">
            <span className={MICRO}>{label}</span>
            <Input
              type="number"
              min={0}
              step="any"
              inputMode="decimal"
              className={cn(FIELD, 'w-36 font-mono')}
              value={typed[id] ?? ''}
              onChange={(event) => {
                setFailed({})
                setTyped({ ...typed, [id]: event.target.value })
              }}
            />
          </label>
        ))}
      </fieldset>
      {changed.length > 0 ? (
        <ul aria-label="What changes" className={cn('border-t', RULE_LINE)}>
          {next.map(({ kind, setup, changes, wrong }, at) => {
            if (changes.length === 0) return null
            const { data: cost, error } = costs[at]
            const problem =
              failed[setup.id] ??
              (wrong
                ? `${wrong.name}: ${wrong.words}`
                : error
                  ? wordsOf(error, 'The cost could not be worked out.')
                  : cost?.refused)
            const price = EXAMPLE[kind === 'option' ? 'option' : 'stock'].price
            return (
              <li key={setup.id} className={cn('border-b py-3 text-sm', RULE_LINE, INSET)}>
                <h3 className="font-medium">{setup.name}</h3>
                <ul>
                  {changes.map((change) => (
                    <li key={change.what}>
                      {change.what}: <span className="text-text-2">{change.from}</span> to{' '}
                      <span className="font-medium">{change.to}</span>
                    </li>
                  ))}
                </ul>
                {problem ? (
                  <p role="alert" className="text-loss">
                    {problem}
                  </p>
                ) : cost ? (
                  <p className="text-text-2">
                    A trade at ₹{price} loses about {rupees.format(cost.at_risk)} at the stop loss
                    {cost.target === null
                      ? ', and has no target'
                      : ` and makes about ${rupees.format(cost.target)} at the target`}
                    . Charges are about {rupees.format(cost.charges)}.
                  </p>
                ) : null}
              </li>
            )
          })}
        </ul>
      ) : null}
    </SidePanel>
  )
}
