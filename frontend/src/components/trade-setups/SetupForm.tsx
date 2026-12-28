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
import { Marked, More } from '@/components/stock-trading/FormParts'
import { useProblemAt, useProblemWithin } from '@/components/stock-trading/problems'
import { Button } from '@/components/ui/button'
import { NativeSelect } from '@/components/ui/native-select'
import { Switch } from '@/components/ui/switch'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { INSET, RULE_LINE } from '@/lib/classes'
import { cn } from '@/lib/utils'
import { FIELD, SettingField, SettingFields } from './SettingField'
import { changedNote, rested, startingRule, startingValues } from './setupDraft'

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

/** A group with an On setting shows it as the row's switch, and its other settings only while on. */
function GroupRow({
  group,
  values,
  place,
  onChange,
}: {
  group: SettingGroup
  values: Values
  place: string
  onChange: (values: Values) => void
}) {
  const canTurnOff = group.fields.some((setting) => setting.id === 'on')
  const on = !canTurnOff || values.on === true
  const shown = useProblemWithin([place]) || on
  return (
    <Row
      title={group.label}
      detail={group.detail}
      toggle={
        canTurnOff
          ? {
              on,
              onChange: (next) =>
                onChange({ ...(next ? values : rested(group.fields, values)), on: next }),
            }
          : undefined
      }
    >
      {shown ? (
        <SettingFields
          fields={group.fields.filter((setting) => setting.id !== 'on')}
          values={values}
          of={group.label}
          place={place}
          onChange={onChange}
        />
      ) : null}
    </Row>
  )
}

/** Groups in two parts: those most traders use or have on, and the rest behind one line. */
function Groups({
  groups,
  main,
  place,
  values,
  saved,
  more,
  children,
  onChange,
}: {
  groups: SettingGroup[]
  /** Always in sight. */
  main: string[]
  place: 'exits' | 'limits'
  values: Record<string, unknown>
  /** As last saved, so a group stays where it is while it is turned on and off. */
  saved: Record<string, unknown>
  more: string
  /** Rows of its own, each with its place and whether it was saved on. */
  children?: { id: string; on: boolean; row: ReactNode }[]
  onChange: (values: Record<string, unknown>) => void
}) {
  const isMain = ({ id }: SettingGroup) =>
    main.includes(id) || (saved[id] as Values | undefined)?.on !== false
  const rowOf = (group: SettingGroup) => (
    <GroupRow
      key={group.id}
      group={group}
      values={values[group.id] as Values}
      place={`${place}.${group.id}`}
      onChange={(next) => onChange({ [group.id]: next })}
    />
  )
  const own = children ?? []
  const rest = groups.filter((group) => !isMain(group))
  const hidden = [...rest.map(({ id }) => id), ...own.filter(({ on }) => !on).map(({ id }) => id)]
  const turnedOn = hidden.filter((id) => (values[id] as { on: boolean }).on).length
  return (
    <>
      <ul>
        {groups.filter(isMain).map(rowOf)}
        {own.filter(({ on }) => on).map(({ row }) => row)}
      </ul>
      {hidden.length > 0 ? (
        <More
          title={more}
          note={turnedOn > 0 ? `${turnedOn} on` : `${hidden.length}, all off`}
          places={hidden.map((id) => `${place}.${id}`)}
        >
          <ul>
            {rest.map(rowOf)}
            {own.filter(({ on }) => !on).map(({ row }) => row)}
          </ul>
        </More>
      ) : null}
    </>
  )
}

/** A rule picker with the chosen rule's own values. */
function RuleFields({
  rules,
  use,
  of,
  place,
  onChange,
}: {
  rules: RuleInfo[]
  use: RuleUse
  of: string
  place: string
  onChange: (use: RuleUse) => void
}) {
  const chosen = rules.find((rule) => rule.id === use.rule)
  const wrong = useProblemAt(`${place}.rule`) !== null
  return (
    <>
      <Marked field={`${place}.rule`} className="flex max-w-full flex-wrap items-center gap-2">
        <NativeSelect
          aria-label={of}
          aria-invalid={wrong}
          className={cn(FIELD, 'w-auto')}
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
      </Marked>
      {chosen ? (
        <SettingFields
          fields={chosen.fields}
          values={use.values}
          of={`${of}, ${chosen.label}`}
          place={`${place}.values`}
          onChange={(values) => onChange({ ...use, values })}
        />
      ) : null}
    </>
  )
}

function detailOf(rules: RuleInfo[], id: string): string | undefined {
  return rules.find((rule) => rule.id === id)?.detail
}

/** The entry settings behind More, by row. */
const MORE_ENTRY = [
  { title: 'When to enter', ids: ['when', 'late', 'again', 'most_stocks', 'first'] },
  {
    title: 'Do not enter when',
    ids: ['most_run_pct', 'most_late_pct', 'spread_pct', 'near_limit_pct', 'with_nifty'],
  },
  { title: 'Order', ids: ['order', 'limit_pct', 'cancel_minutes'] },
]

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
  const named = (ids: string[]) => settings.entry.filter((item) => ids.includes(item.id))
  /** These settings of the entry, without those this kind of strategy does not have. */
  const general = (...ids: string[]): ReactNode => (
    <SettingFields
      fields={named(ids)}
      all={settings.entry}
      values={values}
      of="Entry"
      place="entry"
      onChange={(next) => setEntry(next as Partial<SetupConfig['entry']>)}
    />
  )
  const addable = settings.rules.find(
    (rule) => !entry.confirmations.some((used) => used.rule === rule.id)
  )
  const moreRows = MORE_ENTRY.filter(({ ids }) => named(ids).length > 0)
  const moreFields = named(moreRows.flatMap(({ ids }) => ids))
  return (
    <>
      <ul>
        <Row title="What to trade">{general('stocks', 'symbols', 'candle', 'direction')}</Row>
        <Row title="Start a trade when" detail={detailOf(settings.rules, entry.trigger.rule)}>
          <RuleFields
            rules={triggers}
            use={entry.trigger}
            of="Start a trade when"
            place="entry.trigger"
            onChange={(trigger) => setEntry({ trigger })}
          />
        </Row>
        {entry.confirmations.map((used, index) => (
          <Row
            // react-doctor-disable-next-line react-doctor/no-array-index-as-key -- a row is its place in the list, and NumberInput shows the strategy's own number whenever its text differs
            key={index}
            title={`Confirmation ${index + 1}`}
            detail={detailOf(settings.rules, used.rule)}
          >
            <RuleFields
              rules={settings.rules}
              use={used}
              of={`Confirmation ${index + 1}`}
              place={`entry.confirmations.${index}`}
              onChange={(use) => setConfirmation(index, { ...use, candle: used.candle })}
            />
            {candle && candle.choices.length > 1 ? (
              <SettingField
                setting={{ ...candle, label: 'on candles of' }}
                value={used.candle}
                of={`Confirmation ${index + 1}`}
                place={`entry.confirmations.${index}.candle`}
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
        <Row title={entry.confirmations.length > 0 ? 'More confirmations' : 'Confirmations'}>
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
          {/* With one confirmation or none there is nothing to choose. */}
          {entry.confirmations.length > 1 || values.needed !== 0 ? general('needed') : null}
        </Row>
      </ul>
      {moreFields.length > 0 ? (
        <More
          title="More entry settings"
          note={changedNote(moreFields, values)}
          places={moreFields.map(({ id }) => `entry.${id}`)}
        >
          <ul>
            {moreRows.map(({ title, ids }) => (
              <Row key={title} title={title}>
                {general(...ids)}
              </Row>
            ))}
          </ul>
        </More>
      ) : null}
    </>
  )
}

function OppositeRow({ settings, config, onExits }: ExitRowProps) {
  const { opposite } = config.exits
  const shown = useProblemWithin(['exits.opposite']) || opposite.on
  const fields = settings.rules.find((rule) => rule.id === opposite.rule)?.fields ?? []
  return (
    <Row
      title="Opposite signal"
      detail="Closes a buy when this rule turns to sell, and a sell when it turns to buy."
      toggle={{
        on: opposite.on,
        onChange: (on) =>
          onExits({
            opposite: {
              ...opposite,
              values: on ? opposite.values : rested(fields, opposite.values),
              on,
            },
          }),
      }}
    >
      {shown ? (
        <RuleFields
          rules={settings.rules.filter((rule) => rule.trigger)}
          use={opposite}
          of="Opposite signal"
          place="exits.opposite"
          onChange={({ rule, values }) => onExits({ opposite: { ...opposite, rule, values } })}
        />
      ) : null}
    </Row>
  )
}

function PartialRow({ settings, config, onExits }: ExitRowProps) {
  const { partial } = config.exits
  const shown = useProblemWithin(['exits.partial']) || partial.on
  const setParts = (parts: Values[]) => onExits({ partial: { ...partial, parts } })
  return (
    <Row
      title="Partial exit"
      detail="Closes part of the trade at a gain and lets the rest run."
      toggle={{
        on: partial.on,
        onChange: (on) =>
          onExits({
            partial: {
              ...partial,
              parts: on
                ? partial.parts
                : partial.parts.map((part) => rested(settings.partial, part)),
              on,
            },
          }),
      }}
    >
      {shown ? (
        <>
          {partial.parts.map((part, index) => (
            // react-doctor-disable-next-line react-doctor/no-array-index-as-key -- a row is its place in the list, and NumberInput shows the strategy's own number whenever its text differs
            <span key={index} className="flex w-full flex-wrap items-center gap-x-5 gap-y-2">
              <SettingFields
                fields={settings.partial}
                values={part}
                of={`Part ${index + 1}`}
                place={`exits.partial.parts.${index}`}
                onChange={(values) =>
                  setParts(partial.parts.map((old, at) => (at === index ? values : old)))
                }
              />
              {partial.parts.length > 1 ? (
                <Button
                  variant="outline"
                  className={BAND_BUTTON}
                  aria-label={`Remove part ${index + 1}`}
                  onClick={() => setParts(partial.parts.filter((_, at) => at !== index))}
                >
                  Remove
                </Button>
              ) : null}
            </span>
          ))}
          <Button
            variant="outline"
            className={BAND_BUTTON}
            disabled={partial.parts.length >= settings.most_partial_exits}
            onClick={() =>
              setParts([...partial.parts, { ...startingValues(settings.partial), at_pct: null }])
            }
          >
            <Plus />
            Add a part
          </Button>
          <label className="flex items-center gap-2 text-sm">
            <Switch
              checked={partial.stop_to_entry}
              onCheckedChange={(next) => onExits({ partial: { ...partial, stop_to_entry: next } })}
            />
            Then move the stop loss to the entry price
          </label>
        </>
      ) : null}
    </Row>
  )
}

interface ExitRowProps {
  settings: SetupSettings
  config: SetupConfig
  onExits: (change: Record<string, unknown>) => void
}

function ExitPart({ settings, saved, config, onChange }: PartProps) {
  const onExits = (change: Record<string, unknown>) =>
    onChange({ ...config, exits: { ...config.exits, ...change } as SetupConfig['exits'] })
  const row = { settings, config, onExits }
  return (
    <Groups
      groups={settings.exits}
      main={['stop', 'target', 'trail']}
      place="exits"
      values={config.exits}
      saved={saved.exits}
      more="More exits"
      onChange={onExits}
    >
      {[
        {
          id: 'opposite',
          on: saved.exits.opposite.on,
          row: <OppositeRow key="opposite" {...row} />,
        },
        { id: 'partial', on: saved.exits.partial.on, row: <PartialRow key="partial" {...row} /> },
      ]}
    </Groups>
  )
}

function LimitPart({ settings, saved, config, onChange }: PartProps) {
  return (
    <Groups
      groups={settings.limits}
      main={['loss', 'trades', 'open']}
      place="limits"
      values={config.limits}
      saved={saved.limits}
      more="More limits"
      onChange={(change) => onChange({ ...config, limits: { ...config.limits, ...change } })}
    />
  )
}

const WEEKDAYS = ['mon', 'tue', 'wed', 'thu', 'fri']

/** The days to trade on, as one row of buttons. */
function WeekdayPicker({
  days,
  values,
  onChange,
}: {
  days: Setting[]
  values: Values
  onChange: (values: Values) => void
}) {
  return (
    <Marked field="times.mon" className="flex flex-wrap items-center gap-2 text-sm">
      <span className="text-text-2">Trade on</span>
      {days.map(({ id, label }) => (
        <Button
          key={id}
          variant={values[id] === true ? 'default' : 'outline'}
          className={BAND_BUTTON}
          aria-label={label}
          aria-pressed={values[id] === true}
          onClick={() => onChange({ ...values, [id]: values[id] !== true })}
        >
          {`${id[0].toUpperCase()}${id.slice(1)}`}
        </Button>
      ))}
    </Marked>
  )
}

/** Settings in one column, those in `more` behind one line. */
function PlainPart({
  title,
  detail,
  fields,
  more = [],
  values,
  place,
  onChange,
}: {
  title: string
  detail?: string
  fields: Setting[]
  more?: string[]
  values: Values
  place: string
  onChange: (values: Values) => void
}) {
  const days = fields.filter(({ id }) => WEEKDAYS.includes(id))
  const rest = fields.filter(({ id }) => more.includes(id))
  const column = (shown: Setting[], after?: ReactNode) => (
    <div className="flex w-full flex-col items-start gap-3">
      <SettingFields
        fields={shown}
        all={fields}
        values={values}
        of={title}
        place={place}
        onChange={onChange}
      />
      {after}
    </div>
  )
  return (
    <>
      <ul>
        <Row title={title} detail={detail}>
          {column(fields.filter((field) => !rest.includes(field) && !days.includes(field)))}
        </Row>
      </ul>
      {rest.length + days.length > 0 ? (
        <More
          title="More settings"
          note={changedNote([...rest, ...days], values)}
          places={[...rest, ...days].map(({ id }) => `${place}.${id}`)}
        >
          <div className={cn('py-3', INSET)}>
            {column(
              rest,
              days.length > 0 ? (
                <WeekdayPicker days={days} values={values} onChange={onChange} />
              ) : null
            )}
          </div>
        </More>
      ) : null}
    </>
  )
}

interface PartProps {
  settings: SetupSettings
  /** The strategy as last saved. */
  saved: SetupConfig
  config: SetupConfig
  onChange: (config: SetupConfig) => void
}

const PARTS = [
  { value: 'entry', label: 'Entry' },
  { value: 'exits', label: 'Exit' },
  { value: 'quantity', label: 'Quantity' },
  { value: 'limits', label: 'Daily limits' },
  { value: 'times', label: 'Times' },
]
const OPTION_PARTS = [PARTS[0], { value: 'option', label: 'Option' }, ...PARTS.slice(1)]

/** A part's name, marked while something in it has to be corrected. */
function PartTab({ value, label }: { value: string; label: string }) {
  const wrong = useProblemWithin([value])
  return (
    <TabsTrigger value={value}>
      {label}
      {wrong ? (
        <>
          <span aria-hidden className="bg-loss size-2 rounded-full" />
          <span className="sr-only">, needs a change</span>
        </>
      ) : null}
    </TabsTrigger>
  )
}

/** Every setting of a strategy, one part at a time. A part is named as in the strategy itself. */
export function SetupForm({
  part,
  onPart,
  ...props
}: PartProps & { part: string; onPart: (part: string) => void }) {
  const { settings, config, onChange } = props
  const parts = settings.option ? OPTION_PARTS : PARTS
  return (
    <Tabs value={part} onValueChange={onPart} className="gap-0">
      <div className={cn('overflow-x-auto pt-1', INSET)}>
        <TabsList className="border-b-0">
          {parts.map((each) => (
            <PartTab key={each.value} {...each} />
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
              detail="A buy signal on the index buys a call, and a sell signal buys a put."
              fields={settings.option}
              more={[
                'premium_min',
                'premium_max',
                'min_volume',
                'min_oi',
                'flip',
                'last_entry_expiry',
              ]}
              values={config.option ?? {}}
              place="option"
              onChange={(option) => onChange({ ...config, option })}
            />
          </TabsContent>
        ) : null}
        <TabsContent value="exits">
          <ExitPart {...props} />
        </TabsContent>
        <TabsContent value="quantity">
          <PlainPart
            title="Quantity"
            detail={
              settings.option
                ? 'Options are bought in whole lots.'
                : 'A wider stop loss buys fewer shares.'
            }
            fields={settings.quantity}
            more={['least_value', 'most_charges_pct']}
            values={config.quantity}
            place="quantity"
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
                ? undefined
                : 'Signals are read once a day, from the last finished day.'
            }
            fields={settings.times}
            more={['pause', 'pause_from', 'pause_to', 'skip_dates']}
            values={config.times}
            place="times"
            onChange={(times) => onChange({ ...config, times })}
          />
        </TabsContent>
      </div>
    </Tabs>
  )
}
