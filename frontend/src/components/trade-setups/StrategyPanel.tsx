import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import {
  RECORDS_KEY,
  type SavedSetup,
  SETUPS_KEY,
  type SetupKind,
  type SetupSettings,
  tradeSetupsApi,
} from '@/api/trade-setups'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { SidePanel } from '@/components/stock-trading/SidePanel'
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
import { INSET, MICRO } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { showToast } from '@/utils/toast'
import { FIELD } from './SettingField'
import { SetupCostBand } from './SetupCost'
import { SetupForm } from './SetupForm'
import { StrategyHistory } from './StrategyHistory'
import { copyName, hasEmptyNumber, isChanged, NAME_LENGTH, type StrategyDraft } from './setupDraft'

/** Every setting of one strategy. The page holds the draft, so closing the panel keeps it. */
export function StrategyPanel({
  kind,
  setup,
  setups,
  settings,
  draft,
  onDraft,
  onChosen,
}: {
  kind: SetupKind
  setup: SavedSetup
  setups: SavedSetup[]
  settings: SetupSettings
  draft: StrategyDraft
  onDraft: (draft: StrategyDraft | null) => void
  /** Another strategy to change, or null to close the panel. */
  onChosen: (id: number | null) => void
}) {
  const queryClient = useQueryClient()
  const [showHistory, setShowHistory] = useState(false)
  const { name, config } = draft
  const unsaved = isChanged(setup, draft)

  const refresh = () => queryClient.invalidateQueries({ queryKey: SETUPS_KEY })
  const failed = (fallback: string) => (error: unknown) => showToast.error(wordsOf(error, fallback))

  const save = useMutation({
    mutationFn: async () => {
      if (hasEmptyNumber(config)) throw new Error('Fill in every number before saving.')
      await tradeSetupsApi.change(setup.id, name, config)
    },
    onSuccess: async () => {
      showToast.success('Strategy saved.')
      await refresh()
      await queryClient.invalidateQueries({ queryKey: RECORDS_KEY })
      onDraft(null)
    },
    onError: failed('The strategy could not be saved. Try again.'),
  })
  const copy = useMutation({
    mutationFn: async () => {
      if (hasEmptyNumber(config)) throw new Error('Fill in every number before copying.')
      return tradeSetupsApi.add(
        kind,
        copyName(
          setup.name,
          setups.map((other) => other.name)
        ),
        config
      )
    },
    onSuccess: async (id) => {
      await refresh()
      onChosen(id)
      showToast.success('Copy saved. You are now changing the copy.')
    },
    onError: failed('The strategy could not be copied. Try again.'),
  })
  const remove = useMutation({
    mutationFn: () => tradeSetupsApi.remove(setup.id),
    onSuccess: async () => {
      onChosen(null)
      await refresh()
    },
    onError: failed('The strategy could not be deleted. Try again.'),
  })
  const busy = save.isPending || copy.isPending || remove.isPending

  return (
    <SidePanel
      open
      onOpenChange={(open) => !open && onChosen(null)}
      title={setup.name}
      detail={
        unsaved
          ? 'You have changes that are not saved.'
          : 'A change applies to new trades and new tests.'
      }
      footer={
        <>
          <AlertDialog>
            <AlertDialogTrigger asChild>
              <Button
                variant="outline"
                className={cn(BAND_BUTTON, 'mr-auto')}
                disabled={busy || setups.length < 2}
              >
                Delete
              </Button>
            </AlertDialogTrigger>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>Delete {setup.name}?</AlertDialogTitle>
                <AlertDialogDescription>
                  This cannot be undone. Past tests of it stay.
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>Keep it</AlertDialogCancel>
                <AlertDialogAction onClick={() => remove.mutate()}>Delete</AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
          <Button
            variant="outline"
            className={BAND_BUTTON}
            onClick={() => setShowHistory(!showHistory)}
          >
            {showHistory ? 'Back to settings' : 'History'}
          </Button>
          <Button
            variant="outline"
            className={BAND_BUTTON}
            disabled={busy}
            onClick={() => copy.mutate()}
          >
            Save as a copy
          </Button>
          <Button className={BAND_BUTTON} disabled={!unsaved || busy} onClick={() => save.mutate()}>
            Save
          </Button>
        </>
      }
    >
      {showHistory ? (
        <StrategyHistory
          kind={kind}
          setupId={setup.id}
          settings={settings}
          onUse={(next) => {
            onDraft({ name, config: next })
            setShowHistory(false)
            showToast.success('That version is back in the form. Press Save to use it.')
          }}
        />
      ) : (
        <>
          <label className={cn('flex flex-col items-start gap-1 py-3', INSET)}>
            <span className={MICRO}>Name</span>
            <Input
              className={cn(FIELD, 'w-80 max-w-full')}
              maxLength={NAME_LENGTH}
              value={name}
              onChange={(event) => onDraft({ name: event.target.value, config })}
            />
          </label>
          <SetupForm
            settings={settings}
            config={config}
            onChange={(next) => onDraft({ name, config: next })}
          />
          <SetupCostBand kind={kind} config={config} />
        </>
      )}
    </SidePanel>
  )
}
