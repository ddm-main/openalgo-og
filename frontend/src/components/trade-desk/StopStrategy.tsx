import { type DeskRun, tradeDeskApi } from '@/api/trade-desk'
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
import { useDeskAction } from './useDeskAction'

/** Stops a running strategy, once it is confirmed. `named` says which mode, when both run. */
export function StopStrategy({ run, named = false }: { run: DeskRun; named?: boolean }) {
  const stop = useDeskAction(() => tradeDeskApi.stop(run.id), {
    said: 'Stopping. Its open trades close first.',
    fallback: 'The strategy could not be stopped. Try again.',
  })
  const mode = run.mode === 'live' ? 'Live' : 'Sandbox'
  return (
    <AlertDialog>
      <AlertDialogTrigger asChild>
        <Button
          variant="outline"
          size="sm"
          aria-label={named ? `Stop ${run.name} in ${mode}` : `Stop ${run.name}`}
          disabled={run.status !== 'on' || stop.isPending}
        >
          {named ? `Stop ${mode}` : 'Stop'}
        </Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Stop {run.name}?</AlertDialogTitle>
          <AlertDialogDescription>
            Its open trades are closed at the market price and it opens no more.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Keep it running</AlertDialogCancel>
          <AlertDialogAction onClick={() => stop.mutate()}>Stop and close trades</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
