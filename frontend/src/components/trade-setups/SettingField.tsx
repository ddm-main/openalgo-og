import { X } from 'lucide-react'
import { useState } from 'react'
import type { Setting, SettingValue, Values } from '@/api/trade-setups'
import { fullDayText } from '@/components/stock-trading/dates'
import { Marked } from '@/components/stock-trading/FormParts'
import { useProblemAt } from '@/components/stock-trading/problems'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { NativeSelect } from '@/components/ui/native-select'
import { Switch } from '@/components/ui/switch'
import { cn } from '@/lib/utils'
import { applies, withChange } from './setupDraft'

export const FIELD = 'h-11 md:h-9 xl:h-8'

/**
 * A number as it is typed. The text is kept here, so "1." and an empty field
 * survive; the strategy holds the number, or null while there is none.
 */
function NumberInput({
  setting,
  value,
  name,
  wrong,
  disabled,
  onChange,
}: {
  setting: Setting
  value: SettingValue
  name: string
  wrong: boolean
  disabled: boolean
  onChange: (value: number | null) => void
}) {
  const [text, setText] = useState(value === null ? '' : String(value))
  // A value set from outside, such as another strategy, replaces the text.
  const typed = text.trim() === '' ? null : Number(text)
  const shown = typed === value ? text : value === null ? '' : String(value)
  return (
    <Input
      type="number"
      inputMode="decimal"
      aria-label={name}
      aria-invalid={wrong}
      className={cn(FIELD, 'w-28 font-mono')}
      min={setting.min}
      max={setting.max}
      step={setting.whole ? 1 : 'any'}
      disabled={disabled}
      value={shown}
      onChange={(event) => {
        const next = event.target.value
        const number = Number(next)
        setText(next)
        onChange(next.trim() !== '' && Number.isFinite(number) ? number : null)
      }}
    />
  )
}

/** A list of days, kept as one text such as "2027-02-01, 2027-04-08". */
function DatesInput({
  name,
  value,
  disabled,
  onChange,
}: {
  name: string
  value: string
  disabled: boolean
  onChange: (value: string) => void
}) {
  const [next, setNext] = useState('')
  const days = value.split(', ').filter(Boolean)
  return (
    <>
      {days.map((day) => (
        <Button
          key={day}
          variant="outline"
          className={FIELD}
          aria-label={`Remove ${fullDayText(day)}`}
          disabled={disabled}
          onClick={() => onChange(days.filter((each) => each !== day).join(', '))}
        >
          {fullDayText(day)}
          <X />
        </Button>
      ))}
      <Input
        type="date"
        aria-label={name}
        className={cn(FIELD, 'w-40')}
        disabled={disabled}
        value={next}
        onChange={(event) => setNext(event.target.value)}
      />
      <Button
        variant="outline"
        className={FIELD}
        disabled={disabled || next === ''}
        onClick={() => {
          onChange([...new Set([...days, next])].sort().join(', '))
          setNext('')
        }}
      >
        Add date
      </Button>
    </>
  )
}

/**
 * One setting with its label. `of` names what it belongs to, for a screen reader,
 * and `place` is where it is in the strategy, such as `exits.stop.value`.
 */
export function SettingField({
  setting,
  value,
  of,
  place,
  disabled = false,
  onChange,
}: {
  setting: Setting
  value: SettingValue
  of: string
  place: string
  disabled?: boolean
  onChange: (value: SettingValue) => void
}) {
  const name = `${of}: ${setting.label}`
  const wrong = useProblemAt(place) !== null
  if (setting.kind === 'switch') {
    return (
      <Marked field={place} className="flex flex-wrap items-center gap-2">
        <label className="flex min-h-11 items-center gap-2 text-sm md:min-h-9 xl:min-h-8">
          <Switch checked={value === true} disabled={disabled} onCheckedChange={onChange} />
          {setting.label}
        </label>
      </Marked>
    )
  }
  return (
    <Marked
      field={place}
      className="text-text-2 flex max-w-full min-w-0 flex-wrap items-center gap-2 text-sm"
    >
      {setting.label}
      {setting.kind === 'choice' ? (
        <NativeSelect
          aria-label={name}
          aria-invalid={wrong}
          className={cn(FIELD, 'w-auto max-w-full')}
          disabled={disabled}
          value={String(value)}
          onChange={(event) => onChange(event.target.value)}
        >
          {setting.choices.map((choice) => (
            <option key={choice.value} value={choice.value}>
              {choice.label}
            </option>
          ))}
        </NativeSelect>
      ) : setting.kind === 'time' ? (
        <Input
          type="time"
          aria-label={name}
          aria-invalid={wrong}
          className={cn(FIELD, 'w-32')}
          disabled={disabled}
          value={String(value)}
          onChange={(event) => onChange(event.target.value)}
        />
      ) : setting.kind === 'dates' ? (
        <DatesInput name={name} value={String(value)} disabled={disabled} onChange={onChange} />
      ) : setting.kind === 'symbols' ? (
        <Input
          aria-label={name}
          aria-invalid={wrong}
          placeholder="RELIANCE, SBIN"
          className={cn(FIELD, 'w-80 max-w-full')}
          disabled={disabled}
          value={String(value)}
          onChange={(event) => onChange(event.target.value)}
        />
      ) : (
        <NumberInput
          setting={setting}
          value={value}
          name={name}
          wrong={wrong}
          disabled={disabled}
          onChange={onChange}
        />
      )}
      {setting.unit}
    </Marked>
  )
}

/** The settings of a group that can be changed now: they apply, and there is more than one choice. */
const canChange = (setting: Setting, values: Values): boolean =>
  applies(setting, values) && (setting.kind !== 'choice' || setting.choices.length > 1)

/** A group's settings in order, without those that do not apply to what is chosen. */
export function SettingFields({
  fields,
  all = fields,
  values,
  of,
  place,
  disabled,
  onChange,
}: {
  fields: Setting[]
  /** Every setting of the group, when only some of them are shown here. */
  all?: Setting[]
  values: Values
  of: string
  place: string
  disabled?: boolean
  onChange: (values: Values) => void
}) {
  return fields
    .filter((setting) => canChange(setting, values))
    .map((setting) => (
      <SettingField
        key={setting.id}
        setting={setting}
        value={values[setting.id]}
        of={of}
        place={`${place}.${setting.id}`}
        disabled={disabled}
        onChange={(value) => onChange(withChange(all, values, setting.id, value))}
      />
    ))
}
