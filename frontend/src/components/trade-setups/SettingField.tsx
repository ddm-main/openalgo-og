import { useState } from 'react'
import type { Setting, SettingValue, Values } from '@/api/trade-setups'
import { Input } from '@/components/ui/input'
import { NativeSelect } from '@/components/ui/native-select'
import { Switch } from '@/components/ui/switch'
import { cn } from '@/lib/utils'

export const FIELD = 'h-11 md:h-9 xl:h-8'

/**
 * A number as it is typed. The text is kept here, so "1." and an empty field
 * survive; the strategy holds the number, or null while there is none.
 */
function NumberInput({
  setting,
  value,
  name,
  disabled,
  onChange,
}: {
  setting: Setting
  value: SettingValue
  name: string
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
      aria-invalid={value === null && !disabled}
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

/** One setting with its label. `of` names what it belongs to, for a screen reader. */
export function SettingField({
  setting,
  value,
  of,
  disabled = false,
  onChange,
}: {
  setting: Setting
  value: SettingValue
  of: string
  disabled?: boolean
  onChange: (value: SettingValue) => void
}) {
  const name = `${of}: ${setting.label}`
  if (setting.kind === 'switch') {
    return (
      <label className="flex min-h-11 items-center gap-2 text-sm md:min-h-9 xl:min-h-8">
        <Switch checked={value === true} disabled={disabled} onCheckedChange={onChange} />
        {setting.label}
      </label>
    )
  }
  return (
    <span className="text-text-2 flex max-w-full min-w-0 flex-wrap items-center gap-2 text-sm">
      {setting.label}
      {setting.kind === 'choice' ? (
        <NativeSelect
          aria-label={name}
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
          className={cn(FIELD, 'w-32')}
          disabled={disabled}
          value={String(value)}
          onChange={(event) => onChange(event.target.value)}
        />
      ) : setting.kind === 'symbols' ? (
        <Input
          aria-label={name}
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
          disabled={disabled}
          onChange={onChange}
        />
      )}
      {setting.unit}
    </span>
  )
}

/** A group's settings in order, without those that do not apply to what is chosen. */
export function SettingFields({
  fields,
  values,
  of,
  disabled,
  onChange,
}: {
  fields: Setting[]
  values: Values
  of: string
  disabled?: boolean
  onChange: (values: Values) => void
}) {
  return fields
    .filter(({ when }) => when === null || when.values.includes(values[when.field]))
    .map((setting) => (
      <SettingField
        key={setting.id}
        setting={setting}
        value={values[setting.id]}
        of={of}
        disabled={disabled}
        onChange={(value) => onChange({ ...values, [setting.id]: value })}
      />
    ))
}
