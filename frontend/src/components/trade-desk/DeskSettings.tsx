import { useState } from 'react'
import { type DeskSettings, tradeDeskApi } from '@/api/trade-desk'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { Section } from '@/components/stock-trading/Section'
import { FIELD } from '@/components/trade-setups/SettingField'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Switch } from '@/components/ui/switch'
import { INSET } from '@/lib/classes'
import { cn } from '@/lib/utils'
import { useDeskAction } from './useDeskAction'

const SWITCHES: { id: 'review_on' | 'review_exit' | 'live_on'; label: string }[] = [
  { id: 'review_on', label: 'Look at every position at 9:20 each trading day' },
  { id: 'review_exit', label: "Then close this section's own trades that the review says to exit" },
  { id: 'live_on', label: 'Allow setups to start in Live, with real money' },
]

/** What holds for every setup together. */
export function DeskSettingsForm({ saved }: { saved: DeskSettings }) {
  // react-doctor-disable-next-line react-doctor/no-derived-useState -- RunSetups keys this form by the saved settings, so new ones start a new form
  const [draft, setDraft] = useState(saved)
  const [loss, setLoss] = useState(String(saved.total_loss))
  const next = { ...draft, total_loss: Number(loss) }
  const save = useDeskAction(
    async () => {
      if (!(next.total_loss > 0)) throw new Error('Enter the loss limit in rupees.')
      await tradeDeskApi.saveSettings(next)
    },
    { said: 'Settings saved.', fallback: 'The settings could not be saved. Try again.' }
  )
  return (
    <Section
      title="For every setup together"
      detail="Stocks and options share these. A tighter loss limit applies now, a looser one from tomorrow."
      actions={
        <Button
          className={BAND_BUTTON}
          disabled={save.isPending || JSON.stringify(next) === JSON.stringify(saved)}
          onClick={() => save.mutate()}
        >
          Save settings
        </Button>
      }
    >
      <div className={cn('flex flex-col items-start gap-3 py-3 text-sm', INSET)}>
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-3">
            <Switch
              checked={draft.total_on}
              onCheckedChange={(on) => setDraft({ ...draft, total_on: on })}
            />
            Stop every setup for the day once together they lose
          </label>
          <Input
            type="number"
            min={1}
            aria-label="Loss for all setups in rupees"
            className={cn(FIELD, 'w-32 font-mono')}
            disabled={!draft.total_on}
            value={loss}
            onChange={(event) => setLoss(event.target.value)}
          />
          rupees
        </div>
        {SWITCHES.map(({ id, label }) => (
          <label key={id} className="flex items-center gap-3">
            <Switch
              checked={draft[id]}
              disabled={id === 'review_exit' && !draft.review_on}
              onCheckedChange={(on) => setDraft({ ...draft, [id]: on })}
            />
            {label}
          </label>
        ))}
      </div>
    </Section>
  )
}
