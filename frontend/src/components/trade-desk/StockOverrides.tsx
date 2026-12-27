import { useState } from 'react'
import { type StockValues, tradeDeskApi } from '@/api/trade-desk'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { Section } from '@/components/stock-trading/Section'
import { FIELD } from '@/components/trade-setups/SettingField'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { INSET, MICRO, RULE_LINE } from '@/lib/classes'
import { cn } from '@/lib/utils'
import { typedNumber } from './format'
import { useDeskAction } from './useDeskAction'

const NUMBERS = [
  { id: 'stop_pct', label: 'Stop loss (%)' },
  { id: 'target_pct', label: 'Target (%)' },
  { id: 'quantity', label: 'Shares' },
] as const
const EMPTY = { symbol: '', stop_pct: '', target_pct: '', quantity: '' }

const describe = (own: StockValues): string =>
  [
    own.stop_pct === null ? null : `stop loss ${own.stop_pct}%`,
    own.target_pct === null ? null : `target ${own.target_pct}%`,
    own.quantity === null ? null : `${own.quantity} shares`,
  ]
    .filter(Boolean)
    .join(', ')

/** One stock's own stop loss, target or quantity, for today's new trades. */
export function StockOverrides({ overrides }: { overrides: StockValues[] }) {
  const [draft, setDraft] = useState(EMPTY)
  const save = useDeskAction(
    async () => {
      const values = {
        symbol: draft.symbol,
        stop_pct: typedNumber(draft.stop_pct),
        target_pct: typedNumber(draft.target_pct),
        quantity: typedNumber(draft.quantity),
      }
      if (NUMBERS.some(({ id }) => Number.isNaN(values[id]))) {
        throw new Error('Enter numbers above zero, or leave a field empty.')
      }
      await tradeDeskApi.saveStock(values)
    },
    {
      said: 'Saved for today.',
      fallback: 'The values could not be saved. Try again.',
      onDone: () => setDraft(EMPTY),
    }
  )
  const remove = useDeskAction(
    (symbol: string) =>
      tradeDeskApi.saveStock({ symbol, stop_pct: null, target_pct: null, quantity: null }),
    { fallback: 'The values could not be removed. Try again.' }
  )
  const filled = NUMBERS.some(({ id }) => draft[id].trim() !== '')
  return (
    <Section
      title="Own values for one stock"
      detail="Used instead of the strategy's values for today's new trades in that stock."
    >
      <div className={cn('flex flex-wrap items-end gap-3 py-3', INSET)}>
        <label className="flex flex-col gap-1">
          <span className={MICRO}>Stock</span>
          <Input
            className={cn(FIELD, 'w-36')}
            placeholder="SBIN"
            value={draft.symbol}
            onChange={(event) => setDraft({ ...draft, symbol: event.target.value })}
          />
        </label>
        {NUMBERS.map(({ id, label }) => (
          <label key={id} className="flex flex-col gap-1">
            <span className={MICRO}>{label}</span>
            <Input
              type="number"
              min={0}
              step={id === 'quantity' ? 1 : 'any'}
              className={cn(FIELD, 'w-28 font-mono')}
              value={draft[id]}
              onChange={(event) => setDraft({ ...draft, [id]: event.target.value })}
            />
          </label>
        ))}
        <Button
          variant="outline"
          className={BAND_BUTTON}
          disabled={save.isPending || draft.symbol.trim() === '' || !filled}
          onClick={() => save.mutate()}
        >
          Save for today
        </Button>
      </div>
      {overrides.length > 0 ? (
        <ul className={cn('border-t', RULE_LINE)}>
          {overrides.map((own) => (
            <li key={own.symbol} className={cn('flex items-center gap-4 py-1.5 text-sm', INSET)}>
              <span className="w-32 font-medium">{own.symbol}</span>
              <span className="text-text-2 flex-1">{describe(own)}</span>
              <Button
                variant="outline"
                size="sm"
                aria-label={`Remove ${own.symbol}`}
                disabled={remove.isPending}
                onClick={() => remove.mutate(own.symbol)}
              >
                Remove
              </Button>
            </li>
          ))}
        </ul>
      ) : null}
    </Section>
  )
}
