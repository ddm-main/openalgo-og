import { Plus } from 'lucide-react'
import type { ReactNode } from 'react'
import type {
  Confirmation,
  RuleInfo,
  RuleUse,
  Setting,
  SettingGroup,
  SetupConfig,
  SetupSettings,
  Values,
} from '@/api/trade-setups'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { Button } from '@/components/ui/button'
import { NativeSelect } from '@/components/ui/native-select'
import { Switch } from '@/components/ui/switch'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { INSET, RULE_LINE } from '@/lib/classes'
import { cn } from '@/lib/utils'
import { FIELD, SettingField, SettingFields } from './SettingField'
import { startingRule, startingValues } from './setupDraft'

/** One line of the form: what it is on the left, its settings on the right. */
function Row({
  title,
  detail,
  toggle,
  children,
}: {
  title: string
  detail?: string
  toggle?: { on: boolean; onChange: (on: boolean) => void }
  children?: ReactNode
}) {
  return (
    <li
      className={cn(
        'flex flex-wrap items-start gap-x-6 gap-y-2 border-b py-3 last:border-b-0',
        RULE_LINE,
        INSET
      )}
    >
      <div className="w-full lg:w-72">
        {toggle ? (
          <label className="flex items-center gap-3 text-sm font-medium">
            <Switch checked={toggle.on} onCheckedChange={toggle.onChange} />
            {title}
          </label>
        ) : (
          <p className="text-sm font-medium">{title}</p>
        )}
        {detail ? <p className="text-text-2 mt-1 text-sm">{detail}</p> : null}
      </div>
      <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-5 gap-y-2">{children}</div>
    </li>
  )
}

/** A group with an On setting shows it as the row's switch; the rest rest while it is off. */
function GroupRow({
  group,
  values,
  onChange,
}: {
  group: SettingGroup
  values: Values
  onChange: (values: Values) => void
}) {
  const canTurnOff = group.fields.some((setting) => setting.id === 'on')
  const on = !canTurnOff || values.on === true
  return (
    <Row
      title={group.label}
      detail={group.detail}
      toggle={
        canTurnOff ? { on, onChange: (next) => onChange({ ...values, on: next }) } : undefined
      }
    >
      <SettingFields
        fields={group.fields.filter((setting) => setting.id !== 'on')}
        values={values}
        of={group.label}
        disabled={!on}
        onChange={onChange}
      />
    </Row>
  )
}

/** A rule picker with the chosen rule's own values. */
function RuleFields({
  rules,
  use,
  of,
  disabled = false,
  onChange,
}: {
  rules: RuleInfo[]
  use: RuleUse
  of: string
  disabled?: boolean
  onChange: (use: RuleUse) => void
}) {
  const chosen = rules.find((rule) => rule.id === use.rule)
  return (
    <>
      <NativeSelect
        aria-label={of}
        className={cn(FIELD, 'w-auto')}
        disabled={disabled}
        value={use.rule}
        onChange={(event) => {
          const next = rules.find((rule) => rule.id === event.target.value)
          if (next) onChange(startingRule(next))
        }}
      >
        {rules.map((rule) => (
          <option key={rule.id} value={rule.id}>
            {rule.label}
          </option>
        ))}
      </NativeSelect>
      {chosen ? (
        <SettingFields
          fields={chosen.fields}
          values={use.values}
          of={`${of}, ${chosen.label}`}
          disabled={disabled}
          onChange={(values) => onChange({ ...use, values })}
        />
      ) : null}
    </>
  )
}

function detailOf(rules: RuleInfo[], id: string): string | undefined {
  return rules.find((rule) => rule.id === id)?.detail
}

function EntryPart({ settings, config, onChange }: PartProps) {
  const { entry } = config
  const triggers = settings.rules.filter((rule) => rule.trigger)
  const candle = settings.entry.find((setting) => setting.id === 'candle')
  const setEntry = (change: Partial<SetupConfig['entry']>) =>
    onChange({ ...config, entry: { ...entry, ...change } as SetupConfig['entry'] })
  const setConfirmation = (at: number, next: Confirmation) =>
    setEntry({
      confirmations: entry.confirmations.map((old, index) => (index === at ? next : old)),
    })
  const values = entry as unknown as Values
  /** These settings of the entry, without those this kind of setup does not have. */
  const general = (...ids: string[]): ReactNode => (
    <SettingFields
      fields={settings.entry.filter((item) => ids.includes(item.id))}
      values={values}
      of="Entry"
      onChange={(next) => setEntry(next as Partial<SetupConfig['entry']>)}
    />
  )
  const has = (id: string) => settings.entry.some((item) => item.id === id)
  const addable = settings.rules.find(
    (rule) => !entry.confirmations.some((used) => used.rule === rule.id)
  )
  return (
    <ul>
      <Row title="Candles and direction" detail="Signals are read when a candle closes.">
        {general('candle', 'direction')}
      </Row>
      {has('stocks') ? (
        <Row title="Which stocks">{general('stocks', 'symbols', 'most_stocks', 'first')}</Row>
      ) : null}
      <Row title="Start a trade when" detail={detailOf(settings.rules, entry.trigger.rule)}>
        <RuleFields
          rules={triggers}
          use={entry.trigger}
          of="Start a trade when"
          onChange={(trigger) => setEntry({ trigger })}
        />
      </Row>
      {entry.confirmations.map((used, index) => (
        <Row
          // react-doctor-disable-next-line react-doctor/no-array-index-as-key -- a row is its place in the list, and NumberInput shows the setup's own number whenever its text differs
          key={index}
          title={`Confirmation ${index + 1}`}
          detail={detailOf(settings.rules, used.rule)}
        >
          <RuleFields
            rules={settings.rules}
            use={used}
            of={`Confirmation ${index + 1}`}
            onChange={(use) => setConfirmation(index, { ...use, candle: used.candle })}
          />
          {candle ? (
            <SettingField
              setting={{ ...candle, label: 'on candles of' }}
              value={used.candle}
              of={`Confirmation ${index + 1}`}
              onChange={(value) => setConfirmation(index, { ...used, candle: String(value) })}
            />
          ) : null}
          <Button
            variant="outline"
            className={BAND_BUTTON}
            aria-label={`Remove confirmation ${index + 1}`}
            onClick={() =>
              setEntry({ confirmations: entry.confirmations.filter((_, at) => at !== index) })
            }
          >
            Remove
          </Button>
        </Row>
      ))}
      <Row
        title="Confirmations"
        detail="A trade opens only when enough of them agree with its direction."
      >
        <Button
          variant="outline"
          className={BAND_BUTTON}
          disabled={!addable || entry.confirmations.length >= settings.most_confirmations}
          onClick={() =>
            addable &&
            setEntry({
              confirmations: [
                ...entry.confirmations,
                { ...startingRule(addable), candle: String(values.candle) },
              ],
            })
          }
        >
          <Plus />
          Add a confirmation
        </Button>
        {general('needed')}
      </Row>
      <Row title="Do not enter when">
        {general('most_run_pct', 'most_late_pct', 'spread_pct', 'with_nifty')}
      </Row>
      <Row
        title="Order"
        detail="A limit order waits for its price, so it can miss a fast trade. A market order takes the price it gets."
      >
        {general('order', 'limit_pct', 'cancel_minutes')}
      </Row>
    </ul>
  )
}

function ExitPart({ settings, config, onChange }: PartProps) {
  const { exits } = config
  const setExits = (change: Record<string, unknown>) =>
    onChange({ ...config, exits: { ...exits, ...change } as SetupConfig['exits'] })
  const { opposite, partial } = exits
  const setPart = (at: number, values: Values) =>
    setExits({
      partial: { ...partial, parts: partial.parts.map((old, i) => (i === at ? values : old)) },
    })
  return (
    <>
      <p className={cn('text-text-2 py-3 text-sm', INSET)}>
        The first exit that is met closes the trade. A changed setting applies to new trades only.
      </p>
      <ul className={cn('border-t', RULE_LINE)}>
        {settings.exits.map((group) => (
          <GroupRow
            key={group.id}
            group={group}
            values={exits[group.id] as Values}
            onChange={(values) => setExits({ [group.id]: values })}
          />
        ))}
        <Row
          title="Opposite signal"
          detail="Closes a buy when this rule turns to sell, and a sell when it turns to buy."
          toggle={{
            on: opposite.on,
            onChange: (on) => setExits({ opposite: { ...opposite, on } }),
          }}
        >
          <RuleFields
            rules={settings.rules.filter((rule) => rule.trigger)}
            use={opposite}
            of="Opposite signal"
            disabled={!opposite.on}
            onChange={({ rule, values }) => setExits({ opposite: { ...opposite, rule, values } })}
          />
        </Row>
        <Row
          title="Partial exit"
          detail="Closes part of the trade at a gain and lets the rest run. Each part is a share of the first quantity."
          toggle={{ on: partial.on, onChange: (on) => setExits({ partial: { ...partial, on } }) }}
        >
          {partial.parts.map((part, index) => (
            // react-doctor-disable-next-line react-doctor/no-array-index-as-key -- a row is its place in the list, and NumberInput shows the setup's own number whenever its text differs
            <span key={index} className="flex w-full flex-wrap items-center gap-x-5 gap-y-2">
              <SettingFields
                fields={settings.partial}
                values={part}
                of={`Part ${index + 1}`}
                disabled={!partial.on}
                onChange={(values) => setPart(index, values)}
              />
              {partial.parts.length > 1 ? (
                <Button
                  variant="outline"
                  className={BAND_BUTTON}
                  aria-label={`Remove part ${index + 1}`}
                  disabled={!partial.on}
                  onClick={() =>
                    setExits({
                      partial: { ...partial, parts: partial.parts.filter((_, at) => at !== index) },
                    })
                  }
                >
                  Remove
                </Button>
              ) : null}
            </span>
          ))}
          <Button
            variant="outline"
            className={BAND_BUTTON}
            disabled={!partial.on || partial.parts.length >= settings.most_partial_exits}
            onClick={() =>
              setExits({
                partial: {
                  ...partial,
                  parts: [...partial.parts, { ...startingValues(settings.partial), at_pct: null }],
                },
              })
            }
          >
            <Plus />
            Add a part
          </Button>
          <label className="flex items-center gap-2 text-sm">
            <Switch
              checked={partial.stop_to_entry}
              disabled={!partial.on}
              onCheckedChange={(next) => setExits({ partial: { ...partial, stop_to_entry: next } })}
            />
            Then move the stop loss to the entry price
          </label>
        </Row>
      </ul>
    </>
  )
}

function LimitPart({ settings, config, onChange }: PartProps) {
  const { limits } = config
  const setLimits = (change: Record<string, unknown>) =>
    onChange({ ...config, limits: { ...limits, ...change } as SetupConfig['limits'] })
  return (
    <ul>
      {settings.limits.map((group) => (
        <GroupRow
          key={group.id}
          group={group}
          values={limits[group.id] as Values}
          onChange={(values) => setLimits({ [group.id]: values })}
        />
      ))}
      <Row
        title={settings.at_limit.label}
        detail="A locked profit always closes them, because that is what it is for."
      >
        <SettingField
          setting={{ ...settings.at_limit, label: '' }}
          value={limits.at_limit}
          of={settings.at_limit.label}
          onChange={(value) => setLimits({ at_limit: value })}
        />
      </Row>
    </ul>
  )
}

function PlainPart({
  title,
  detail,
  fields,
  values,
  onChange,
}: {
  title: string
  detail: string
  fields: Setting[]
  values: Values
  onChange: (values: Values) => void
}) {
  return (
    <ul>
      <Row title={title} detail={detail}>
        <div className="flex w-full flex-col items-start gap-3">
          <SettingFields fields={fields} values={values} of={title} onChange={onChange} />
        </div>
      </Row>
    </ul>
  )
}

interface PartProps {
  settings: SetupSettings
  config: SetupConfig
  onChange: (config: SetupConfig) => void
}

const PARTS = [
  { value: 'entry', label: 'Entry' },
  { value: 'exit', label: 'Exit' },
  { value: 'quantity', label: 'Quantity' },
  { value: 'limits', label: 'Daily limits' },
  { value: 'times', label: 'Times' },
]
const OPTION_PARTS = [PARTS[0], { value: 'option', label: 'Option' }, ...PARTS.slice(1)]

/** Every setting of a setup, one part at a time. */
export function SetupForm(props: PartProps) {
  const { settings, config, onChange } = props
  const parts = settings.option ? OPTION_PARTS : PARTS
  const lots = settings.option !== null
  return (
    <Tabs defaultValue="entry" className="gap-0">
      <div className={cn('overflow-x-auto pt-1', INSET)}>
        <TabsList className="border-b-0">
          {parts.map((part) => (
            <TabsTrigger key={part.value} value={part.value}>
              {part.label}
            </TabsTrigger>
          ))}
        </TabsList>
      </div>
      <div className={cn('border-t', RULE_LINE)}>
        <TabsContent value="entry">
          <EntryPart {...props} />
        </TabsContent>
        {settings.option ? (
          <TabsContent value="option">
            <PlainPart
              title="Which option"
              detail="Signals are read from the index. A buy signal buys a call and a sell signal buys a put, so the most a trade can lose is what it cost."
              fields={settings.option}
              values={config.option ?? {}}
              onChange={(option) => onChange({ ...config, option })}
            />
          </TabsContent>
        ) : null}
        <TabsContent value="exit">
          <ExitPart {...props} />
        </TabsContent>
        <TabsContent value="quantity">
          <PlainPart
            title="Quantity"
            detail={
              lots
                ? 'Options are bought in whole lots.'
                : 'With the most you accept to lose, a wider stop loss buys fewer shares. Never more than the money in one stock allows.'
            }
            fields={settings.quantity}
            values={config.quantity}
            onChange={(quantity) => onChange({ ...config, quantity })}
          />
        </TabsContent>
        <TabsContent value="limits">
          <LimitPart {...props} />
        </TabsContent>
        <TabsContent value="times">
          <PlainPart
            title="Times"
            detail={
              settings.times.some((setting) => setting.id === 'square_off')
                ? 'Every trade is closed by the last one.'
                : 'Signals are read once a day, from the last finished day.'
            }
            fields={settings.times}
            values={config.times}
            onChange={(times) => onChange({ ...config, times })}
          />
        </TabsContent>
      </div>
    </Tabs>
  )
}
