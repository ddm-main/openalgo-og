import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { type Desk, type ReadyCheck, type TradeMode, tradeDeskApi } from '@/api/trade-desk'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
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
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { NativeSelect } from '@/components/ui/native-select'
import { Segmented } from '@/components/ui/segmented'
import { INSET, MICRO, RULE_LINE } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { showToast } from '@/utils/toast'
import { rupees } from './format'
import { useDeskAction } from './useDeskAction'

function CheckList({ checks }: { checks: ReadyCheck[] }) {
  return (
    <ul aria-label="Ready check" className={cn('border-t', RULE_LINE)}>
      {checks.map((check) => (
        <li
          key={check.label}
          className={cn(
            'flex flex-wrap items-center gap-x-4 gap-y-1 border-b py-2 text-sm last:border-b-0',
            RULE_LINE,
            INSET
          )}
        >
          <span className="w-52 font-medium">{check.label}</span>
          <Badge
            className="w-28"
            variant={check.ok ? 'status-done' : check.needed ? 'status-failed' : 'status-warning'}
          >
            {check.ok ? 'Ready' : check.needed ? 'Not ready' : 'Look at this'}
          </Badge>
          <span className="text-text-2 min-w-0 flex-1 basis-60">{check.words}</span>
        </li>
      ))}
    </ul>
  )
}

const ALL = 'all'

/** One list from several strategies' checks: each check once, with the strategies that fail it. */
function together(found: { name: string; checks: ReadyCheck[] }[]): ReadyCheck[] {
  if (found.length === 1) return found[0].checks
  const labels = [...new Set(found.flatMap(({ checks }) => checks.map(({ label }) => label)))]
  return labels.map((label) => {
    const each = found.flatMap(({ name, checks }) =>
      checks.filter((check) => check.label === label).map((check) => ({ name, check }))
    )
    const failed = each.filter(({ check }) => !check.ok)
    if (failed.length === 0) return each[0].check
    const words = [...new Set(failed.map(({ check }) => check.words))]
    // What every strategy says is said once; the rest names its strategies.
    const said =
      words.length === 1 && failed.length === found.length
        ? words
        : words.map((text) => {
            const names = failed.filter(({ check }) => check.words === text).map(({ name }) => name)
            return `${names.join(', ')}: ${text}`
          })
    return {
      ...failed[0].check,
      needed: failed.some(({ check }) => check.needed),
      words: said.join(' '),
    }
  })
}

/** Choose one strategy or all of them, check they are ready, and start them in Sandbox or Live. */
export function StartSetup({
  desk,
  section,
  first = null,
  firstMode = 'sandbox',
  onClose,
}: {
  desk: Desk
  section: 'stock' | 'option'
  /** The strategy to have chosen at first. */
  first?: number | null
  firstMode?: TradeMode
  onClose: () => void
}) {
  const [chosenId, setChosenId] = useState<number | typeof ALL | null>(first)
  const [mode, setMode] = useState<TradeMode>(firstMode)
  const [confirming, setConfirming] = useState(false)
  // A hidden strategy is started only when it is the one asked for.
  const setups = desk.setups.filter((item) => !item.hidden || item.id === first)
  const setup = setups.find((item) => item.id === chosenId) ?? setups[0]
  const all = chosenId === ALL
  const running = new Set(
    desk.runs.flatMap((run) => (run.mode === mode && run.status !== 'off' ? [run.setup_id] : []))
  )
  const on = !all && running.has(setup.id)
  const targets = all ? setups.filter((item) => !running.has(item.id)) : on ? [] : [setup]
  const name = all ? `all ${section} strategies` : setup.name
  const { settings } = desk
  const money = section === 'stock' ? settings.stock_money : settings.option_money
  const most = section === 'stock' ? settings.stock_open : settings.option_open

  // react-doctor-disable-next-line react-doctor/query-mutation-missing-invalidation -- the check only reads, so nothing on the page goes out of date
  const check = useMutation({
    mutationFn: async () => {
      const found = []
      for (const target of targets) {
        const { ready, checks } = await tradeDeskApi.check(target.id, mode)
        found.push({ name: target.name, ready, checks })
      }
      return { ready: found.every((each) => each.ready), checks: together(found) }
    },
    onError: (error) =>
      showToast.error(wordsOf(error, 'The check could not be done. Try again in a minute.')),
  })
  const start = useDeskAction(
    async () => {
      for (const target of targets) await tradeDeskApi.start(target.id, mode)
    },
    {
      said: all ? 'Strategies started.' : 'Strategy started.',
      fallback: 'The strategy could not be started. Try again in a minute.',
      onDone: onClose,
    }
  )
  const busy = check.isPending || start.isPending
  /** Start checks by itself first, so one press is enough when everything is ready. */
  const begin = () => {
    if (check.data?.ready) setConfirming(true)
    else check.mutate(undefined, { onSuccess: ({ ready }) => ready && setConfirming(true) })
  }

  return (
    <SidePanel
      open
      onOpenChange={(open) => !open && onClose()}
      title="Start a strategy"
      detail="It trades today's live prices from the next candle, and goes on every trading day until you stop it."
      footer={
        <>
          <Button
            variant="outline"
            className={BAND_BUTTON}
            disabled={busy || targets.length === 0}
            onClick={() => check.mutate()}
          >
            {check.isPending ? 'Checking' : 'Check'}
          </Button>
          <Button className={BAND_BUTTON} disabled={busy || targets.length === 0} onClick={begin}>
            Start in {mode === 'live' ? 'Live' : 'Sandbox'}
          </Button>
        </>
      }
    >
      <div className={cn('flex flex-wrap items-end gap-x-8 gap-y-3 py-3', INSET)}>
        <label className="flex max-w-full flex-col gap-1">
          <span className={MICRO}>Strategy</span>
          <NativeSelect
            className={cn(FIELD, 'w-auto max-w-full')}
            disabled={busy}
            value={all ? ALL : setup.id}
            onChange={(event) => {
              setChosenId(event.target.value === ALL ? ALL : Number(event.target.value))
              check.reset()
            }}
          >
            {setups.length > 1 ? <option value={ALL}>All {section} strategies</option> : null}
            {setups.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
                {item.kind === 'swing' ? ' (swing)' : ''}
              </option>
            ))}
          </NativeSelect>
        </label>
        <div className="flex flex-col gap-1">
          <span className={MICRO}>Trade in</span>
          <Segmented
            aria-label="Trade in"
            value={mode}
            options={[
              { value: 'sandbox', label: 'Sandbox', disabled: busy },
              { value: 'live', label: 'Live', disabled: busy },
            ]}
            onValueChange={(value) => {
              setMode(value === 'live' ? 'live' : 'sandbox')
              check.reset()
            }}
          />
        </div>
        {targets.length === 0 ? (
          <p className="text-text-2 pb-1.5 text-sm">
            {all
              ? 'All of them are already running.'
              : `It is already running in ${mode === 'live' ? 'Live' : 'Sandbox'}. Changes you save are used from the next candle, so it needs no restart.`}
          </p>
        ) : null}
        {settings[section === 'stock' ? 'live_stock' : 'live_option'] ? null : (
          <p className="text-text-2 pb-1.5 text-sm">
            Live is off for {section === 'stock' ? 'stocks' : 'options'} in Settings.
          </p>
        )}
      </div>
      {check.data ? <CheckList checks={check.data.checks} /> : null}
      <AlertDialog open={confirming} onOpenChange={setConfirming}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {mode === 'live' ? `Start ${name} with real money?` : `Start ${name} in Sandbox?`}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {mode === 'live'
                ? 'Real orders go to your broker without asking again until you stop. Trades can lose more than the stop loss when a price jumps. '
                : 'Trades are made with practice money at real prices until you stop. '}
              {section === 'stock' ? 'Stock' : 'Option'} strategies may use {rupees.format(money)}{' '}
              together and hold {most} trades at once.
              {settings.total_on
                ? ` New trades stop for the day once every strategy together loses ${rupees.format(settings.total_loss)}.`
                : ' No loss limit is set for every strategy together.'}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Not now</AlertDialogCancel>
            <AlertDialogAction onClick={() => start.mutate()}>
              Start in {mode === 'live' ? 'Live' : 'Sandbox'}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </SidePanel>
  )
}
