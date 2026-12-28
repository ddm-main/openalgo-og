import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { flushSync } from 'react-dom'
import {
  RECORDS_KEY,
  type SavedSetup,
  SETUPS_KEY,
  type SetupKind,
  type SetupSettings,
  tradeSetupsApi,
} from '@/api/trade-setups'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { Marked, ProblemLine } from '@/components/stock-trading/FormParts'
import { goToField, type Problem, Problems } from '@/components/stock-trading/problems'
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
import { fieldOf, wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { showToast } from '@/utils/toast'
import { FIELD } from './SettingField'
import { SetupCostBand, useSetupCost } from './SetupCost'
import { SetupForm } from './SetupForm'
import { StrategyHistory } from './StrategyHistory'
import { copyName, isChanged, NAME_LENGTH, type StrategyDraft, wrongNumbers } from './setupDraft'

/** A saved strategy trades only once it is started, which is easy to miss after a change. */
function savedWords(running: boolean | undefined): string {
  if (running === undefined) return 'Strategy saved.'
  return running
    ? 'Strategy saved. New trades use it from the next candle.'
    : 'Strategy saved. It is not running. Press Run on this page to start it.'
}

/** Every setting of one strategy. The page holds the draft, so closing the panel keeps it. */
export function StrategyPanel({
  kind,
  setup,
  setups,
  settings,
  draft,
  onDraft,
  running,
  onChosen,
}: {
  kind: SetupKind
  setup: SavedSetup
  setups: SavedSetup[]
  settings: SetupSettings
  draft: StrategyDraft
  onDraft: (draft: StrategyDraft | null) => void
  /** Whether it is trading now; undefined until that is read. */
  running: boolean | undefined
  /** Another strategy to change, or null to close the panel. */
  onChosen: (id: number | null) => void
}) {
  const queryClient = useQueryClient()
  const [showHistory, setShowHistory] = useState(false)
  const { name, config } = draft
  const [part, setPart] = useState('entry')
  /** What the last save was refused for. It stands until something is changed. */
  const [refused, setRefused] = useState<Problem | null>(null)
  const unsaved = isChanged(setup, draft)
  const numbers = wrongNumbers(config, settings)
  const trial = useSetupCost(kind, config, numbers.length === 0)
  const other = trial.problem ?? refused
  const problems = numbers.length > 0 ? numbers : other ? [other] : []

  const change = (next: StrategyDraft) => {
    setRefused(null)
    onDraft(next)
  }
  /** Open the part a setting is in, then bring the setting into view. */
  const show = (field: string) => {
    flushSync(() => {
      setShowHistory(false)
      if (field !== 'name') setPart(field.split('.')[0])
    })
    goToField(field)
  }
  /** Whether every number can be sent; if not, goes to the first wrong one. The server checks the rest. */
  const isReady = (): boolean => {
    const [first] = numbers
    if (first?.field) show(first.field)
    return numbers.length === 0
  }

  const refresh = () => queryClient.invalidateQueries({ queryKey: SETUPS_KEY })
  const failed = (fallback: string) => (error: unknown) => {
    const field = fieldOf(error)
    if (!field) return showToast.error(wordsOf(error, fallback))
    setRefused({ field, words: wordsOf(error, fallback) })
    show(field)
  }

  const save = useMutation({
    mutationFn: () => tradeSetupsApi.change(setup.id, name, config),
    onSuccess: async () => {
      showToast.success(savedWords(running))
      await refresh()
      await queryClient.invalidateQueries({ queryKey: RECORDS_KEY })
      onDraft(null)
    },
    onError: failed('The strategy could not be saved. Try again.'),
  })
  const copy = useMutation({
    mutationFn: () =>
      tradeSetupsApi.add(
        kind,
        copyName(
          setup.name,
          setups.map((other) => other.name)
        ),
        config
      ),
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
          <ProblemLine problems={problems} onShow={show} />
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
            onClick={() => isReady() && copy.mutate()}
          >
            Save as a copy
          </Button>
          <Button
            className={BAND_BUTTON}
            disabled={!unsaved || busy}
            onClick={() => isReady() && save.mutate()}
          >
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
            change({ name, config: next })
            setShowHistory(false)
            showToast.success('That version is back in the form. Press Save to use it.')
          }}
        />
      ) : (
        <Problems.Provider value={problems}>
          <div className={cn('py-3', INSET)}>
            <Marked field="name" className="flex flex-col items-start gap-1">
              <label className="flex w-full flex-col items-start gap-1">
                <span className={MICRO}>Name</span>
                <Input
                  className={cn(FIELD, 'w-80 max-w-full')}
                  aria-invalid={problems.some((problem) => problem.field === 'name')}
                  maxLength={NAME_LENGTH}
                  value={name}
                  onChange={(event) => change({ name: event.target.value, config })}
                />
              </label>
            </Marked>
          </div>
          <SetupForm
            settings={settings}
            saved={setup.config}
            config={config}
            part={part}
            onPart={setPart}
            onChange={(next) => change({ name, config: next })}
          />
          <SetupCostBand trial={trial} />
        </Problems.Provider>
      )}
    </SidePanel>
  )
}
