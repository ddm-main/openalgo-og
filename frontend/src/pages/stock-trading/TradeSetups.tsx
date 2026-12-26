import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router'
import {
  type SavedSetup,
  SETUPS_KEY,
  type SetupConfig,
  type SetupSettings,
  tradeSetupsApi,
} from '@/api/trade-setups'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { Loading, Problem, Section } from '@/components/stock-trading/Section'
import { FIELD } from '@/components/trade-setups/SettingField'
import { SetupForm } from '@/components/trade-setups/SetupForm'
import { hasEmptyNumber, sameSetup } from '@/components/trade-setups/setupDraft'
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
import { NativeSelect } from '@/components/ui/native-select'
import { PageHeader } from '@/components/ui/page-header'
import { INSET, MICRO, RULE_LINE } from '@/lib/classes'
import { cn } from '@/lib/utils'
import { showToast } from '@/utils/toast'

const TITLE = 'Trade setups'

const wordsOf = (error: unknown, fallback: string) =>
  error instanceof Error && error.message ? error.message : fallback

/** A name no saved setup has: "Copy of X", then "Copy of X 2". */
function copyName(name: string, taken: string[]): string {
  const base = `Copy of ${name}`.slice(0, 55)
  let next = base
  for (let count = 2; taken.includes(next); count += 1) next = `${base} ${count}`
  return next
}

interface Draft {
  name: string
  config: SetupConfig
}

/** One setup being edited. The page holds the draft, so looking at another setup keeps it. */
function SetupEditor({
  setup,
  setups,
  settings,
  draft,
  onDraft,
  onChosen,
}: {
  setup: SavedSetup
  setups: SavedSetup[]
  settings: SetupSettings
  draft: Draft
  onDraft: (draft: Draft | null) => void
  onChosen: (id: number) => void
}) {
  const queryClient = useQueryClient()
  const { name, config } = draft
  const unsaved = name.trim() !== setup.name || !sameSetup(config, setup.config)

  const refresh = () => queryClient.invalidateQueries({ queryKey: SETUPS_KEY })
  const failed = (fallback: string) => (error: unknown) => showToast.error(wordsOf(error, fallback))

  const save = useMutation({
    mutationFn: async () => {
      if (hasEmptyNumber(config)) throw new Error('Fill in every number before saving.')
      await tradeSetupsApi.change(setup.id, name, config)
    },
    onSuccess: async () => {
      showToast.success('Setup saved.')
      await refresh()
      onDraft(null)
    },
    onError: failed('The setup could not be saved. Try again.'),
  })
  const copy = useMutation({
    mutationFn: async () => {
      if (hasEmptyNumber(config)) throw new Error('Fill in every number before copying.')
      return tradeSetupsApi.add(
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
    onError: failed('The setup could not be copied. Try again.'),
  })
  const remove = useMutation({
    mutationFn: () => tradeSetupsApi.remove(setup.id),
    onSuccess: () => refresh(),
    onError: failed('The setup could not be deleted. Try again.'),
  })
  const busy = save.isPending || copy.isPending || remove.isPending

  return (
    <Section
      title={setup.name}
      detail={
        unsaved
          ? 'You have changes that are not saved.'
          : 'A change applies to new trades and new tests.'
      }
      actions={
        <div className="flex flex-wrap items-center gap-2">
          <AlertDialog>
            <AlertDialogTrigger asChild>
              <Button
                variant="outline"
                className={BAND_BUTTON}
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
            disabled={busy}
            onClick={() => copy.mutate()}
          >
            Save as a copy
          </Button>
          <Button className={BAND_BUTTON} disabled={!unsaved || busy} onClick={() => save.mutate()}>
            Save
          </Button>
        </div>
      }
    >
      <label className={cn('flex flex-col items-start gap-1 pt-3', INSET)}>
        <span className={MICRO}>Name</span>
        <Input
          className={cn(FIELD, 'w-80 max-w-full')}
          maxLength={60}
          value={name}
          onChange={(event) => onDraft({ name: event.target.value, config })}
        />
      </label>
      <SetupForm
        settings={settings}
        config={config}
        onChange={(next) => onDraft({ name, config: next })}
      />
    </Section>
  )
}

export default function TradeSetups() {
  const query = useQuery({ queryKey: SETUPS_KEY, queryFn: tradeSetupsApi.setups })
  const [chosenId, setChosenId] = useState<number | null>(null)
  const [drafts, setDrafts] = useState<Record<number, Draft | null>>({})

  if (!query.data) {
    return (
      <div data-page-flush>
        <PageHeader title={TITLE} />
        {query.isError ? (
          <Problem>
            {wordsOf(query.error, 'Your setups could not be loaded. Reload the page.')}
          </Problem>
        ) : (
          <Loading>Loading your setups</Loading>
        )}
      </div>
    )
  }
  const { setups, settings } = query.data
  const setup = setups.find((item) => item.id === chosenId) ?? setups[0]
  return (
    <div data-page-flush className="flex min-w-0 flex-col">
      <PageHeader
        title={TITLE}
        description="When to enter, when to exit, how much, and when to stop for the day. No orders are placed from here."
      />
      <div className={cn('flex flex-wrap items-center gap-2 border-b py-3', RULE_LINE, INSET)}>
        <NativeSelect
          aria-label="Setup to change"
          className={cn(FIELD, 'w-auto max-w-full')}
          value={setup.id}
          onChange={(event) => setChosenId(Number(event.target.value))}
        >
          {setups.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </NativeSelect>
        <Button asChild variant="outline" className={BAND_BUTTON}>
          <Link to="/stock-trading/past-tests">Test on past days</Link>
        </Button>
      </div>
      <SetupEditor
        key={setup.id}
        setup={setup}
        setups={setups}
        settings={settings}
        draft={drafts[setup.id] ?? { name: setup.name, config: setup.config }}
        onDraft={(draft) => setDrafts((all) => ({ ...all, [setup.id]: draft }))}
        onChosen={setChosenId}
      />
    </div>
  )
}
