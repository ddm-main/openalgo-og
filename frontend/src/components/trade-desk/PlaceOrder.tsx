import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router'
import type { DayStock } from '@/api/stock-trading'
import {
  type Desk,
  type OrderAsked,
  type OrderPlan,
  orderOpinionKey,
  orderPlanKey,
  tradeDeskApi,
} from '@/api/trade-desk'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { KINDS_OF } from '@/components/stock-trading/holds'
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
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { KeyValueList } from '@/components/ui/key-value-list'
import { NativeSelect } from '@/components/ui/native-select'
import { Segmented } from '@/components/ui/segmented'
import { INSET, MICRO, RULE_LINE } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { priceText, rupees, typedNumber } from './format'
import { useDeskAction } from './useDeskAction'

const PLAN_MS = 5_000
const OPINION_MS = 2_000
const SAID = {
  take: 'The AI check agrees',
  smaller: 'The AI check would trade half of this',
  skip: 'The AI check is against this trade',
} as const
const NUMBERS = [
  { id: 'stop_pct', label: 'Stop loss (%)' },
  { id: 'target_pct', label: 'Target (%)' },
  { id: 'quantity', label: 'Shares' },
] as const

type Side = 'buy' | 'sell'
type Allowed = Extract<OrderPlan, { refused: null }>

const MODES = { sandbox: 'Sandbox', live: 'Live' } as const
const WORDS = { buy: 'Buy', sell: 'Sell' } as const

function Numbers({ plan }: { plan: Allowed }) {
  return (
    <KeyValueList
      aria-label="The order"
      className={INSET}
      items={[
        { label: 'Price now', value: priceText(plan.price) },
        { label: 'Shares', value: plan.quantity },
        { label: 'Amount', value: rupees.format(plan.amount) },
        { label: 'Stop loss', value: priceText(plan.stop) },
        { label: 'Target', value: plan.target === null ? null : priceText(plan.target) },
        { label: 'Loss at the stop loss', value: rupees.format(plan.risk) },
      ]}
    />
  )
}

/** What the trader's AI models say about the order. It advises only; the trader decides. */
function Opinion({ asked }: { asked: OrderAsked }) {
  const { data, isError } = useQuery({
    queryKey: orderOpinionKey(asked),
    queryFn: () => tradeDeskApi.orderOpinion(asked),
    refetchInterval: ({ state }) => (state.data?.state === 'asking' ? OPINION_MS : false),
    refetchOnWindowFocus: false,
    retry: false,
  })
  return (
    <output className="text-sm">
      {isError || data?.state === 'none'
        ? 'No AI answered the check. You can still decide yourself.'
        : data?.state === 'answered'
          ? `${SAID[data.answer]}: ${data.reason} (${data.by})`
          : data?.state === 'off'
            ? 'The AI check is off.'
            : 'Asking your AI models about this trade.'}
    </output>
  )
}

/** The order for one stock, with the strategy that will manage it. */
function OrderForm({ stock, desk, onClose }: { stock: DayStock; desk: Desk; onClose: () => void }) {
  const runs = desk.runs
    .filter(
      ({ kind, status }) => status === 'on' && KINDS_OF[stock.hold].some((each) => each === kind)
    )
    // Practice money is offered first.
    .sort((one, other) => Number(one.mode === 'live') - Number(other.mode === 'live'))
  const [runId, setRunId] = useState<number | null>(null)
  const [side, setSide] = useState<Side>(stock.side === 'sell' ? 'sell' : 'buy')
  const [typed, setTyped] = useState({ stop_pct: '', target_pct: '', quantity: '' })
  const [confirming, setConfirming] = useState<Allowed | null>(null)
  const run = runs.find(({ id }) => id === runId) ?? runs[0]
  const chosen: Side = run?.kind === 'swing' ? 'buy' : side
  const own = {
    stop_pct: typedNumber(typed.stop_pct),
    target_pct: typedNumber(typed.target_pct),
    quantity: typedNumber(typed.quantity),
  }
  const unread = Object.values(own).some((value) => Number.isNaN(value))
  const asked = { run_id: run?.id ?? 0, symbol: stock.symbol, side: chosen, ...own }
  const query = useQuery({
    queryKey: orderPlanKey(asked),
    queryFn: () => tradeDeskApi.planOrder(asked),
    enabled: run !== undefined && !unread && confirming === null,
    refetchInterval: PLAN_MS,
    gcTime: 0,
  })
  const plan = unread ? undefined : query.data
  const confirmed = ({ quantity, stop_pct, target_pct }: Allowed): OrderAsked => ({
    ...asked,
    quantity,
    stop_pct,
    target_pct,
  })
  const place = useDeskAction((order: Allowed) => tradeDeskApi.placeOrder(confirmed(order)), {
    said: 'Your order is being placed.',
    fallback: 'The order could not be placed. Look at your open trades, then try again.',
    onDone: onClose,
  })
  if (!run) {
    return (
      <div className={cn('flex flex-col items-start gap-3 py-4 text-sm', INSET)}>
        <p>
          Start a strategy for this stock first. It looks after the stop loss and the target, and
          closes the trade.
        </p>
        <Button variant="outline" className={BAND_BUTTON} asChild>
          <Link to="/stock-trading/strategies">Open Strategies</Link>
        </Button>
      </div>
    )
  }
  const where = MODES[run.mode]
  return (
    <>
      <div className={cn('flex flex-wrap items-end gap-x-6 gap-y-3 py-3', INSET)}>
        <div className="flex flex-col gap-1">
          <span className={MICRO}>Side</span>
          <Segmented
            aria-label="Side"
            value={chosen}
            options={[
              { value: 'buy', label: 'Buy' },
              { value: 'sell', label: 'Sell', disabled: run.kind === 'swing' },
            ]}
            onValueChange={(value) => setSide(value === 'sell' ? 'sell' : 'buy')}
          />
        </div>
        <label className="flex max-w-full flex-col gap-1">
          <span className={MICRO}>Managed by</span>
          <NativeSelect
            className={cn(FIELD, 'w-auto max-w-full')}
            value={run.id}
            onChange={(event) => setRunId(Number(event.target.value))}
          >
            {runs.map(({ id, name, mode }) => (
              <option key={id} value={id}>
                {name}, {MODES[mode]}
              </option>
            ))}
          </NativeSelect>
        </label>
        {NUMBERS.map(({ id, label }) => (
          <label key={id} className="flex flex-col gap-1">
            <span className={MICRO}>{label}</span>
            <Input
              inputMode="decimal"
              className={cn(FIELD, 'w-24 font-mono')}
              placeholder={
                plan?.refused === null ? String(plan[id] === null ? '' : plan[id]) : undefined
              }
              value={typed[id]}
              onChange={(event) => setTyped({ ...typed, [id]: event.target.value })}
            />
          </label>
        ))}
      </div>
      <div className={cn('border-t', RULE_LINE)}>
        {unread ? (
          <Problem>Enter numbers above zero, or leave a field empty.</Problem>
        ) : query.isError ? (
          <Problem>{wordsOf(query.error, 'The order could not be worked out. Try again.')}</Problem>
        ) : plan === undefined ? (
          <Loading>Working out the order</Loading>
        ) : plan.refused === null ? (
          <Numbers plan={plan} />
        ) : (
          <Problem>{plan.refused}</Problem>
        )}
      </div>
      <p className={cn('text-text-2 py-3 text-sm', INSET)}>
        {run.name} manages this trade by its own rules, and it counts in that strategy's limits and
        results. An empty field uses the strategy's value.
      </p>
      <div className={cn('flex justify-end gap-2 border-t py-3', RULE_LINE, INSET)}>
        <Button
          className={BAND_BUTTON}
          disabled={plan?.refused !== null || query.isError || place.isPending}
          onClick={() => plan?.refused === null && setConfirming(plan)}
        >
          {WORDS[chosen]} in {where}
        </Button>
      </div>
      <AlertDialog
        open={confirming !== null}
        onOpenChange={(open) => (open ? undefined : setConfirming(null))}
      >
        {confirming ? (
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>
                {WORDS[chosen]} {confirming.quantity} {stock.symbol}{' '}
                {run.mode === 'live' ? 'with real money' : 'in Sandbox'}?
              </AlertDialogTitle>
              <AlertDialogDescription>
                {run.mode === 'live'
                  ? 'A real order goes to your broker. It can lose more than the stop loss when the price jumps. '
                  : 'This uses practice money at the real price. '}
                About {rupees.format(confirming.amount)} at {priceText(confirming.price)}, with a
                stop loss {confirming.stop_pct.toFixed(2)}% away, which would lose about{' '}
                {rupees.format(confirming.risk)}.
              </AlertDialogDescription>
            </AlertDialogHeader>
            {desk.settings.ai_check ? <Opinion asked={confirmed(confirming)} /> : null}
            <AlertDialogFooter>
              <AlertDialogCancel>Not now</AlertDialogCancel>
              <AlertDialogAction onClick={() => place.mutate(confirming)}>
                {WORDS[chosen]} in {where}
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        ) : null}
      </AlertDialog>
    </>
  )
}

/** Opens the order for a stock on today's list. */
export function PlaceOrder({ stock, desk }: { stock: DayStock; desk: Desk }) {
  const [open, setOpen] = useState(false)
  return (
    <SidePanel
      open={open}
      onOpenChange={setOpen}
      title={`Trade ${stock.symbol}`}
      detail="Nothing is sent until you confirm."
      trigger={
        <Button variant="outline" size="sm" aria-label={`Trade ${stock.symbol}`}>
          Trade
        </Button>
      }
    >
      <OrderForm stock={stock} desk={desk} onClose={() => setOpen(false)} />
    </SidePanel>
  )
}
