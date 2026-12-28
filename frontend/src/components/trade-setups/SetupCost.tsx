import { useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router'
import {
  type SetupConfig,
  type SetupCost,
  type SetupKind,
  tradeSetupsApi,
  type Values,
} from '@/api/trade-setups'
import type { Problem } from '@/components/stock-trading/problems'
import { Input } from '@/components/ui/input'
import { INSET, MICRO, MISSING, RULE_LINE } from '@/lib/classes'
import { fieldOf, wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { FIELD } from './SettingField'

const rupees = new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
  maximumFractionDigits: 0,
})
const percent = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 1 })

/** Long enough that typing a number asks once, not once a digit. */
const SETTLE_MS = 400

function useSettled<T>(value: T): T {
  const [settled, setSettled] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), SETTLE_MS)
    return () => clearTimeout(timer)
  }, [value])
  return settled
}

/** The strategy's loss for the day in rupees, or null when it cannot be read from the form. */
function dayLossOf(config: SetupConfig): number | null {
  const { by, rupees: amount, percent: share } = config.limits.loss as Values
  const loss = by === 'percent' ? (Number(share) * Number(config.quantity.capital)) / 100 : amount
  return Number(loss) > 0 ? Number(loss) : null
}

function warningsOf(cost: SetupCost, dayLoss: number | null): string[] {
  const words: string[] = []
  if (dayLoss !== null && cost.at_risk >= dayLoss) {
    words.push(
      `One stop loss would lose about ${rupees.format(cost.at_risk)}, and Loss for the day is ${rupees.format(dayLoss)}. So one losing trade ends the day.`
    )
  }
  if (cost.held_back && cost.risk_set !== null) {
    words.push(
      `You set ${rupees.format(cost.risk_set)} as the most to lose, but only about ${rupees.format(cost.at_risk)} is at risk, because "Most money in one stock" keeps the trade small. Raise it, or lower the loss to match.`
    )
  }
  if (cost.large) {
    words.push(
      `Charges take ${percent.format(cost.charges_pct)}% of ${cost.target === null ? 'what the trade risks' : 'what the target makes'}. A larger trade or a wider target leaves more for you.`
    )
  }
  return words
}

function Figure({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex flex-col gap-1">
      <dt className={MICRO}>{label}</dt>
      <dd className="font-mono text-sm">{value}</dd>
    </div>
  )
}

/** Asks the server what one trade costs, which also checks the strategy as it is being changed. */
export function useSetupCost(kind: SetupKind, config: SetupConfig, complete: boolean) {
  const option = kind === 'option'
  const [price, setPrice] = useState(option ? '150' : '500')
  const [lot, setLot] = useState('65')
  const asked = useSettled(
    useMemo(
      () => ({ config, price: Number(price), lot: option ? Number(lot) : 1 }),
      [config, price, lot, option]
    )
  )
  const ready = complete && asked.price > 0 && asked.lot > 0
  const { data, error } = useQuery({
    queryKey: ['trade-setups', 'cost', kind, asked],
    queryFn: () => tradeSetupsApi.cost(kind, asked.config, asked.price, asked.lot),
    enabled: ready,
    retry: false,
    placeholderData: (before) => before,
  })
  const field = ready ? fieldOf(error) : null
  const problem: Problem | null =
    error && field ? { field, words: wordsOf(error, 'Change this setting.') } : null
  return {
    option,
    price,
    setPrice,
    lot,
    setLot,
    ready,
    error,
    problem,
    dayLoss: dayLossOf(asked.config),
    cost: ready && !error ? data : undefined,
  }
}

/** What one trade of the strategy puts in, risks, makes and pays, as it is being changed. */
export function SetupCostBand({ trial }: { trial: ReturnType<typeof useSetupCost> }) {
  const { option, price, setPrice, lot, setLot, ready, error, problem, cost, dayLoss } = trial
  const said = !ready
    ? 'Fill in every number to see what a trade costs.'
    : problem
      ? 'Correct the marked setting to see what a trade costs.'
      : error
        ? wordsOf(error, 'The cost could not be worked out. Reload the page.')
        : cost?.refused
  const show = (value: number | null | undefined) =>
    cost && !cost.refused && value !== null && value !== undefined ? rupees.format(value) : MISSING
  return (
    <section
      aria-label="What one trade costs"
      className={cn('flex flex-col gap-3 border-t py-3', RULE_LINE, INSET)}
    >
      <div className="flex flex-wrap items-center gap-2 text-sm">
        {option ? 'One trade in an option at' : 'One trade in a stock at'}
        <Input
          type="number"
          min={0.05}
          step="any"
          aria-label="Example price in rupees"
          className={cn(FIELD, 'w-28 font-mono')}
          value={price}
          onChange={(event) => setPrice(event.target.value)}
        />
        rupees
        {option ? (
          <>
            with a lot of
            <Input
              type="number"
              min={1}
              aria-label="Example lot size"
              className={cn(FIELD, 'w-24 font-mono')}
              value={lot}
              onChange={(event) => setLot(event.target.value)}
            />
          </>
        ) : null}
      </div>
      <dl className="flex flex-wrap gap-x-8 gap-y-3">
        <Figure
          label="Quantity"
          value={cost && !cost.refused ? cost.quantity.toLocaleString('en-IN') : MISSING}
        />
        <Figure label="Money used" value={show(cost?.value)} />
        <Figure label="Lost at the stop loss" value={show(cost?.at_risk)} />
        <Figure label="Made at the target" value={show(cost?.target)} />
        <Figure label="Charges, buy and sell" value={show(cost?.charges)} />
      </dl>
      <div aria-live="polite" className="flex flex-col gap-1 text-sm">
        {said ? <p className="text-text-2">{said}</p> : null}
        {cost && !cost.refused
          ? warningsOf(cost, dayLoss).map((words) => (
              <p key={words} className="text-warning">
                {words}
              </p>
            ))
          : null}
        {cost && !cost.refused ? (
          <p className="text-text-2">
            Charges use the brokerage you have saved.{' '}
            <Link to="/sandbox/commissions" className="underline underline-offset-2">
              Change it
            </Link>
          </p>
        ) : null}
        {cost?.assumed_stop_pct ? (
          <p className="text-text-2">
            Your stop loss is only known on the day, so this uses{' '}
            {percent.format(cost.assumed_stop_pct)}%.
          </p>
        ) : null}
      </div>
    </section>
  )
}
