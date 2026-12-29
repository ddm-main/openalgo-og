import { useQuery } from '@tanstack/react-query'
import { RotateCcw } from 'lucide-react'
import { useState } from 'react'
import { FRESH_KEY, type Fresh, tradeDeskApi } from '@/api/trade-desk'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { fullDayText } from '@/components/stock-trading/dates'
import { Loading, Problem } from '@/components/stock-trading/Section'
import { SidePanel } from '@/components/stock-trading/SidePanel'
import { FIELD } from '@/components/trade-setups/SettingField'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { INSET, MICRO, RULE_LINE } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { rupees, typedNumber } from './format'
import { useDeskAction } from './useDeskAction'

const MONEY = [
  { id: 'stock_money', label: 'Money for stocks' },
  { id: 'option_money', label: 'Money for options' },
] as const
const LEAST = 1000

const tradesText = (count: number): string => `${count} ${count === 1 ? 'trade' : 'trades'}`

function Rounds({ rounds }: { rounds: Fresh['rounds'] }) {
  if (rounds.length === 0) return null
  return (
    <section className={cn('border-t py-3 text-sm', RULE_LINE, INSET)}>
      <h3 className="font-medium">Earlier rounds</h3>
      <ul className="mt-2 flex flex-col gap-3">
        {rounds.map((round) => (
          <li key={round.number}>
            <p>
              Round {round.number}, until {fullDayText(round.ended_at.slice(0, 10))}:{' '}
              {tradesText(round.trades)}, {round.wins} won,{' '}
              <span className="font-mono">{rupees.format(round.net)}</span> after charges
            </p>
            <ul className="text-text-2">
              {round.strategies.map(({ setup_id, name, trades, net }) => (
                <li key={setup_id}>
                  {name}: {tradesText(trades)},{' '}
                  <span className="font-mono">{rupees.format(net)}</span>
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
    </section>
  )
}

function FreshForm({ fresh, onDone }: { fresh: Fresh; onDone: () => void }) {
  const [typed, setTyped] = useState<Record<string, string>>({})
  const [stock, option] = MONEY.map(({ id }) => typedNumber(typed[id] ?? String(fresh[id])))
  const start = useDeskAction(
    (money: { stock_money: number; option_money: number }) => tradeDeskApi.startFresh(money),
    {
      said: 'Sandbox starts fresh.',
      fallback: 'Sandbox could not be cleared. Nothing was changed. Try again.',
      onDone,
    }
  )
  const enough = (stock ?? 0) >= LEAST && (option ?? 0) >= LEAST
  const total = (stock ?? 0) + (option ?? 0)
  return (
    <>
      <div className={cn('flex flex-col gap-3 py-3 text-sm', INSET)}>
        <p>
          Clears every Sandbox order, position, holding and result, for stocks and for options.
          Trades made in Sandbox from other pages go too.
        </p>
        <p>
          Now: {tradesText(fresh.trades)}, {rupees.format(fresh.net)} after charges.
          {fresh.open > 0
            ? ` ${fresh.open} still open: ${fresh.open === 1 ? 'it ends' : 'they end'} at the last price.`
            : ''}
        </p>
        <p>
          Your strategies keep running with the same settings. Past tests and saved prices stay.
        </p>
      </div>
      <div className={cn('flex flex-wrap gap-6 py-3', INSET)}>
        {MONEY.map(({ id, label }) => (
          <label key={id} className="flex flex-col gap-1">
            <span className={MICRO}>{label}</span>
            <Input
              inputMode="numeric"
              className={cn(FIELD, 'w-32 font-mono')}
              value={typed[id] ?? String(fresh[id])}
              onChange={(event) => setTyped({ ...typed, [id]: event.target.value })}
            />
          </label>
        ))}
      </div>
      {enough ? null : <Problem>Enter 1,000 rupees or more for each.</Problem>}
      <div className={cn('flex justify-end py-3', INSET)}>
        <AlertDialog>
          <AlertDialogTrigger asChild>
            <Button variant="destructive" disabled={!enough || start.isPending}>
              Start fresh
            </Button>
          </AlertDialogTrigger>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Clear the Sandbox?</AlertDialogTitle>
              <AlertDialogDescription>
                {fresh.trades > 0
                  ? `${tradesText(fresh.trades)} are cleared, and their results are kept under Earlier rounds. `
                  : ''}
                Sandbox starts again with {rupees.format(total)}. This cannot be undone.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>Keep everything</AlertDialogCancel>
              <AlertDialogAction
                onClick={() => {
                  if (stock && option) start.mutate({ stock_money: stock, option_money: option })
                }}
              >
                Clear and start fresh
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </div>
      <Rounds rounds={fresh.rounds} />
    </>
  )
}

function FreshPanel({ onDone }: { onDone: () => void }) {
  const query = useQuery({ queryKey: FRESH_KEY, queryFn: tradeDeskApi.fresh })
  if (query.data) return <FreshForm fresh={query.data} onDone={onDone} />
  return query.isError ? (
    <Problem>{wordsOf(query.error, 'The Sandbox could not be read. Try again.')}</Problem>
  ) : (
    <Loading>Reading the Sandbox</Loading>
  )
}

/** Clears the Sandbox once confirmed, and lists what the rounds before made. */
export function StartFresh() {
  const [open, setOpen] = useState(false)
  return (
    <SidePanel
      title="Start fresh"
      detail="Clear the Sandbox and begin again. Live is not touched."
      open={open}
      onOpenChange={setOpen}
      trigger={
        <Button variant="outline" className={BAND_BUTTON}>
          <RotateCcw aria-hidden />
          Start fresh
        </Button>
      }
    >
      <FreshPanel onDone={() => setOpen(false)} />
    </SidePanel>
  )
}
