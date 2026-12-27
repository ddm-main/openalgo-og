import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { type Desk, type ReadyCheck, type TradeMode, tradeDeskApi } from '@/api/trade-desk'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { Section } from '@/components/stock-trading/Section'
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

/** Choose a setup, check it is ready, and start it in Sandbox or Live. */
export function StartSetup({ desk }: { desk: Desk }) {
  const [chosenId, setChosenId] = useState<number | null>(null)
  const [mode, setMode] = useState<TradeMode>('sandbox')
  const [confirming, setConfirming] = useState(false)
  const setup = desk.setups.find((item) => item.id === chosenId) ?? desk.setups[0]

  // react-doctor-disable-next-line react-doctor/query-mutation-missing-invalidation -- the check only reads, so nothing on the page goes out of date
  const check = useMutation({
    mutationFn: () => tradeDeskApi.check(setup.id, mode),
    onError: (error) =>
      showToast.error(wordsOf(error, 'The check could not be done. Try again in a minute.')),
  })
  const start = useDeskAction(() => tradeDeskApi.start(setup.id, mode), {
    said: 'Setup started.',
    fallback: 'The setup could not be started. Try again in a minute.',
    onDone: check.reset,
  })
  const busy = check.isPending || start.isPending
  const ready = check.data?.ready === true

  return (
    <Section
      title="Start a setup"
      detail="Check it first. Start is offered once everything it needs is ready."
      actions={
        <div className="flex flex-wrap gap-2">
          <Button
            variant="outline"
            className={BAND_BUTTON}
            disabled={busy}
            onClick={() => check.mutate()}
          >
            {check.isPending ? 'Checking' : 'Check'}
          </Button>
          <Button
            className={BAND_BUTTON}
            disabled={busy || !ready}
            onClick={() => (mode === 'live' ? setConfirming(true) : start.mutate())}
          >
            Start in {mode === 'live' ? 'Live' : 'Sandbox'}
          </Button>
        </div>
      }
    >
      <div className={cn('flex flex-wrap items-end gap-x-8 gap-y-3 py-3', INSET)}>
        <label className="flex max-w-full flex-col gap-1">
          <span className={MICRO}>Setup</span>
          <NativeSelect
            className={cn(FIELD, 'w-auto max-w-full')}
            disabled={busy}
            value={setup.id}
            onChange={(event) => {
              setChosenId(Number(event.target.value))
              check.reset()
            }}
          >
            {desk.setups.map((item) => (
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
        {desk.settings.live_on ? null : (
          <p className="text-text-2 pb-1.5 text-sm">Live is off in the settings below.</p>
        )}
      </div>
      {check.data ? <CheckList checks={check.data.checks} /> : null}
      <AlertDialog open={confirming} onOpenChange={setConfirming}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Start {setup.name} with real money?</AlertDialogTitle>
            <AlertDialogDescription>
              It will send real orders to your broker by itself until you stop it. Trades can lose
              more than the stop loss when a price jumps.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Not now</AlertDialogCancel>
            <AlertDialogAction onClick={() => start.mutate()}>Start in Live</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Section>
  )
}
