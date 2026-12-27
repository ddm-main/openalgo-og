import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { useState } from 'react'
import {
  type SavedSetup,
  SETUPS_KEY,
  type SetupKind,
  type SetupSettings,
  tradeSetupsApi,
} from '@/api/trade-setups'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { NativeSelect } from '@/components/ui/native-select'
import { MICRO } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { showToast } from '@/utils/toast'
import { FIELD } from './SettingField'
import { NAME_LENGTH, startingRule } from './setupDraft'

/** Asks for a name and an entry signal, and starts the rest from a strategy already saved. */
export function NewStrategy({
  kind,
  setups,
  settings,
  onAdded,
}: {
  kind: SetupKind
  setups: SavedSetup[]
  settings: SetupSettings
  onAdded: (id: number) => void
}) {
  const queryClient = useQueryClient()
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [fromId, setFromId] = useState<number | null>(null)
  const [signal, setSignal] = useState('')
  const from = setups.find((setup) => setup.id === fromId) ?? setups[0]
  const add = useMutation({
    mutationFn: () => {
      const rule = settings.rules.find((each) => each.id === signal)
      const { config } = from
      return tradeSetupsApi.add(
        kind,
        name.trim(),
        rule ? { ...config, entry: { ...config.entry, trigger: startingRule(rule) } } : config
      )
    },
    onSuccess: async (id) => {
      await queryClient.invalidateQueries({ queryKey: SETUPS_KEY })
      setOpen(false)
      onAdded(id)
    },
    onError: (error) =>
      showToast.error(wordsOf(error, 'The strategy could not be saved. Try again.')),
  })
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (next) {
          setName('')
          setSignal('')
          setFromId(null)
        }
        setOpen(next)
      }}
    >
      <DialogTrigger asChild>
        <Button className={BAND_BUTTON}>
          <Plus aria-hidden />
          New strategy
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>New strategy</DialogTitle>
          <DialogDescription>Every other setting can be changed after this.</DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-4">
          <label className="flex flex-col gap-1">
            <span className={MICRO}>Name</span>
            <Input
              className={FIELD}
              maxLength={NAME_LENGTH}
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className={MICRO}>Start from</span>
            <NativeSelect
              className={cn(FIELD, 'w-full')}
              value={from.id}
              onChange={(event) => setFromId(Number(event.target.value))}
            >
              {setups.map((setup) => (
                <option key={setup.id} value={setup.id}>
                  {setup.name}
                </option>
              ))}
            </NativeSelect>
          </label>
          <label className="flex flex-col gap-1">
            <span className={MICRO}>Start a trade when</span>
            <NativeSelect
              className={cn(FIELD, 'w-full')}
              value={signal}
              onChange={(event) => setSignal(event.target.value)}
            >
              <option value="">Same as {from.name}</option>
              {settings.rules
                .filter((rule) => rule.trigger)
                .map((rule) => (
                  <option key={rule.id} value={rule.id}>
                    {rule.label}
                  </option>
                ))}
            </NativeSelect>
          </label>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => setOpen(false)}>
            Cancel
          </Button>
          <Button disabled={add.isPending || name.trim() === ''} onClick={() => add.mutate()}>
            Create
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
