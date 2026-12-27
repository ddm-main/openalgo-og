import type {
  RuleUse,
  Setting,
  SettingGroup,
  SettingValue,
  SetupConfig,
  SetupSettings,
  Values,
} from '@/api/trade-setups'

/** One setting that two versions of a strategy do not share. */
export interface Change {
  what: string
  from: string
  to: string
}

const NONE = 'None'
const OFF = 'Off'

function valueText(setting: Setting, value: SettingValue | undefined): string {
  if (value === null || value === undefined || value === '') return NONE
  if (setting.kind === 'switch') return value === true ? 'On' : OFF
  const choice = setting.choices.find((each) => each.value === value)?.label
  return `${choice ?? value}${setting.unit === '%' ? '%' : setting.unit ? ` ${setting.unit}` : ''}`
}

/** The settings in use: one that only counts beside another choice is left out. */
const inUse = (fields: Setting[], values: Values): Setting[] =>
  fields.filter(({ when }) => when === null || when.values.includes(values[when.field]))

const listText = (fields: Setting[], values: Values): string =>
  inUse(fields, values)
    .map((setting) => `${setting.label} ${valueText(setting, values[setting.id])}`)
    .join(', ')

function fieldChanges(of: string, fields: Setting[], old: Values, now: Values): Change[] {
  const shown = new Set([...inUse(fields, old), ...inUse(fields, now)])
  return fields
    .filter((setting) => shown.has(setting) && old[setting.id] !== now[setting.id])
    .map((setting) => ({
      what: of ? `${of}, ${setting.label}` : setting.label,
      from: valueText(setting, old[setting.id]),
      to: valueText(setting, now[setting.id]),
    }))
}

function groupChanges(group: SettingGroup, old: Values, now: Values): Change[] {
  const canTurnOff = group.fields.some((setting) => setting.id === 'on')
  const fields = group.fields.filter((setting) => setting.id !== 'on')
  const text = (values: Values) => (values.on === true ? listText(fields, values) || 'On' : OFF)
  if (canTurnOff && old.on !== now.on) {
    return [{ what: group.label, from: text(old), to: text(now) }]
  }
  // What a switched off part is set to does nothing.
  if (canTurnOff && now.on !== true) return []
  return fieldChanges(group.label, fields, old, now)
}

/** What changed in a strategy from one version to the next, in the words of its form. */
export function changesOf(settings: SetupSettings, old: SetupConfig, now: SetupConfig): Change[] {
  const ruleText = (use: RuleUse | undefined, candle?: string): string => {
    if (!use) return NONE
    const rule = settings.rules.find((each) => each.id === use.rule)
    const sizes = settings.entry.find((setting) => setting.id === 'candle')
    const values = rule ? listText(rule.fields, use.values) : ''
    const on = candle && sizes ? `on ${valueText(sizes, candle)}` : ''
    const inside = [values, on].filter(Boolean).join(', ')
    return `${rule?.label ?? use.rule}${inside ? ` (${inside})` : ''}`
  }
  const texts: Change[] = [
    {
      what: 'Start a trade when',
      from: ruleText(old.entry.trigger),
      to: ruleText(now.entry.trigger),
    },
  ]
  const most = Math.max(old.entry.confirmations.length, now.entry.confirmations.length)
  for (let at = 0; at < most; at += 1) {
    const before = old.entry.confirmations[at]
    const after = now.entry.confirmations[at]
    texts.push({
      what: `Confirmation ${at + 1}`,
      from: ruleText(before, before?.candle),
      to: ruleText(after, after?.candle),
    })
  }
  const partText = ({ exits }: SetupConfig): string =>
    exits.partial.on
      ? [
          ...exits.partial.parts.map((part) => listText(settings.partial, part)),
          exits.partial.stop_to_entry ? 'then the stop loss moves to the entry price' : '',
        ]
          .filter(Boolean)
          .join('; ')
      : OFF
  const opposite = ({ exits }: SetupConfig): string =>
    exits.opposite.on ? ruleText(exits.opposite) : OFF
  const values = (config: SetupConfig) => config.entry as unknown as Values
  const of = (part: Record<string, unknown>, group: SettingGroup) => part[group.id] as Values
  return [
    ...texts.filter((each) => each.from !== each.to),
    ...fieldChanges('', settings.entry, values(old), values(now)),
    ...settings.exits.flatMap((group) =>
      groupChanges(group, of(old.exits, group), of(now.exits, group))
    ),
    ...[
      { what: 'Opposite signal', from: opposite(old), to: opposite(now) },
      { what: 'Partial exit', from: partText(old), to: partText(now) },
    ].filter((each) => each.from !== each.to),
    ...fieldChanges('Quantity', settings.quantity, old.quantity, now.quantity),
    ...settings.limits.flatMap((group) =>
      groupChanges(group, of(old.limits, group), of(now.limits, group))
    ),
    ...fieldChanges('Times', settings.times, old.times, now.times),
    ...(settings.option
      ? fieldChanges('Option', settings.option, old.option ?? {}, now.option ?? {})
      : []),
  ]
}
