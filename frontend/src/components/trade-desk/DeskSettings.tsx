import { useState } from 'react'
import { Link } from 'react-router'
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

const SWITCHES: {
  id:
    | 'total_close'
    | 'review_on'
    | 'review_exit'
    | 'live_stock'
    | 'live_option'
    | 'live_profit'
    | 'save_options'
    | 'live_candles'
    | 'day_message'
    | 'skip_held'
    | 'ai_check'
    | 'ai_two'
  label: string
}[] = [
  { id: 'total_close', label: 'Then close their open trades too, not only stop new ones' },
  { id: 'review_on', label: 'Look at every position at 9:20 each trading day' },
  {
    id: 'review_exit',
    label: "Then close this section's own trades that the review says to exit",
  },
  {
    id: 'day_message',
    label: 'Send the result of the day to your alert channels after 15:35',
  },
  { id: 'skip_held', label: 'Do not trade a stock you already hold for delivery' },
  {
    id: 'ai_check',
    label: 'Ask your AI models before each new trade. They can only agree, halve it or refuse it',
  },
  { id: 'ai_two', label: 'Ask two AI models each time, and go by the more careful answer' },
  { id: 'live_stock', label: 'Allow stock strategies to start in Live, with real money' },
  { id: 'live_option', label: 'Allow option strategies to start in Live, with real money' },
  { id: 'live_profit', label: 'Start Live only after a profit in Sandbox, after charges' },
  {
    id: 'save_options',
    label: 'Save option prices each evening, so an option can be tested after it expires',
  },
  {
    id: 'live_candles',
    label: "Build candles from live prices, and check them against your broker's",
  },
]

const SECTIONS = [
  { label: 'Stocks', money: 'stock_money', open: 'stock_open' },
  { label: 'Options', money: 'option_money', open: 'option_open' },
] as const

/** What holds for every strategy together. */
export function DeskSettingsForm({ saved }: { saved: DeskSettings }) {
  // react-doctor-disable-next-line react-doctor/no-derived-useState -- DeskSettingsPanel keys this form by the saved settings, so new ones start a new form
  const [draft, setDraft] = useState(saved)
  const [loss, setLoss] = useState(String(saved.total_loss))
  const [days, setDays] = useState(String(saved.live_days))
  // react-doctor-disable-next-line react-doctor/no-derived-useState -- DeskSettingsPanel keys this form by the saved settings, so new ones start a new form
  const [limits, setLimits] = useState({
    stock_money: String(saved.stock_money),
    stock_open: String(saved.stock_open),
    option_money: String(saved.option_money),
    option_open: String(saved.option_open),
  })
  const next = {
    ...draft,
    total_loss: Number(loss),
    live_days: Number(days),
    stock_money: Number(limits.stock_money),
    stock_open: Number(limits.stock_open),
    option_money: Number(limits.option_money),
    option_open: Number(limits.option_open),
  }
  const save = useDeskAction(
    async () => {
      if (!(next.total_loss > 0)) throw new Error('Enter the loss limit in rupees.')
      if (!(next.stock_money > 0 && next.option_money > 0)) {
        throw new Error('Enter the money for stocks and for options in rupees.')
      }
      if (!(Number.isInteger(next.stock_open) && Number.isInteger(next.option_open))) {
        throw new Error('Enter the most open trades as whole numbers.')
      }
      if (!(Number.isInteger(next.live_days) && next.live_days >= 1 && next.live_days <= 250)) {
        throw new Error('Enter 1 to 250 Sandbox days before Live.')
      }
      await tradeDeskApi.saveSettings(next)
    },
    { said: 'Settings saved.', fallback: 'The settings could not be saved. Try again.' }
  )
  return (
    <Section
      title="For every strategy together"
      detail="Sandbox and Live are counted apart. A tighter loss limit applies now, a looser one from tomorrow."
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
        {SECTIONS.map(({ label, money, open }) => (
          <div key={label} className="flex flex-wrap items-center gap-3">
            {label} may use together
            <Input
              type="number"
              min={1000}
              aria-label={`Money for ${label.toLowerCase()} in rupees`}
              className={cn(FIELD, 'w-32 font-mono')}
              value={limits[money]}
              onChange={(event) => setLimits({ ...limits, [money]: event.target.value })}
            />
            rupees and hold
            <Input
              type="number"
              min={1}
              max={50}
              aria-label={`Most open trades for ${label.toLowerCase()}`}
              className={cn(FIELD, 'w-20 font-mono')}
              value={limits[open]}
              onChange={(event) => setLimits({ ...limits, [open]: event.target.value })}
            />
            trades at once
          </div>
        ))}
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-3">
            <Switch
              checked={draft.total_on}
              onCheckedChange={(on) => setDraft({ ...draft, total_on: on })}
            />
            Stop every strategy for the day once together they lose
          </label>
          <Input
            type="number"
            min={1}
            aria-label="Loss for all strategies in rupees"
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
              disabled={
                (id === 'review_exit' && !draft.review_on) ||
                (id === 'total_close' && !draft.total_on) ||
                (id === 'ai_two' && !draft.ai_check)
              }
              onCheckedChange={(on) => setDraft({ ...draft, [id]: on })}
            />
            {label}
          </label>
        ))}
        <p className="text-text-2">
          Your AI models are under{' '}
          <Link to="/agent/config/models" className="underline">
            Agent, Models
          </Link>
          . The default one is asked first. If too few answer, the trade is not placed.
        </p>
        <div className="flex flex-wrap items-center gap-3">
          Start Live only after trading in Sandbox on
          <Input
            type="number"
            min={1}
            max={250}
            aria-label="Sandbox days needed before Live"
            className={cn(FIELD, 'w-20 font-mono')}
            value={days}
            onChange={(event) => setDays(event.target.value)}
          />
          days
        </div>
      </div>
    </Section>
  )
}
