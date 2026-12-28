import type {
  RuleInfo,
  RuleUse,
  SavedSetup,
  Setting,
  SetupConfig,
  SetupSettings,
  Values,
} from '@/api/trade-setups'
import { numberProblem, type Problem } from '@/components/stock-trading/problems'

export function startingValues(fields: Setting[]): Values {
  return Object.fromEntries(fields.map((setting) => [setting.id, setting.default]))
}

/** A rule at its starting values. */
export function startingRule(rule: RuleInfo): RuleUse {
  return { rule: rule.id, values: startingValues(rule.fields) }
}

/** Whether a setting applies to what is chosen beside it. */
export const applies = ({ when }: Setting, values: Values): boolean =>
  when === null || when.values.includes(values[when.field])

/** A setting's name without its hint, such as "(0 means no limit)". */
const plainName = (setting: Setting): string => setting.label.replace(/ \([^)]*\)/g, '')

/** The settings with one changed. A number that no longer applies cannot stay wrong unseen. */
export function withChange(fields: Setting[], values: Values, id: string, value: Values[string]) {
  const next: Values = { ...values, [id]: value }
  for (const setting of fields) {
    const hidden = setting.kind === 'number' && !applies(setting, next)
    if (hidden && numberProblem(next[setting.id], setting)) next[setting.id] = setting.default
  }
  return next
}

/** Settings being turned off, whose wrong numbers go back to their starting values. */
export function rested(fields: Setting[], values: Values): Values {
  const wrong = fields.filter(
    (setting) => setting.kind === 'number' && numberProblem(values[setting.id], setting)
  )
  return { ...values, ...startingValues(wrong) }
}

/** Some settings in the form: where they are, what they are called, and their values. */
interface Part {
  place: string
  of: string
  fields: Setting[]
  values: Values
}

/** Every setting in use, in the order of the form. What is turned off is left out. */
function partsOf(config: SetupConfig, settings: SetupSettings): Part[] {
  const { entry, exits } = config
  const ofRule = (use: RuleUse, place: string, of: string): Part => ({
    place: `${place}.values`,
    of,
    fields: settings.rules.find((rule) => rule.id === use.rule)?.fields ?? [],
    values: use.values,
  })
  const ofGroups = (name: 'exits' | 'limits'): Part[] =>
    settings[name].flatMap(({ id, label, fields }) => {
      const values = config[name][id] as Values
      return values.on === false ? [] : [{ place: `${name}.${id}`, of: label, fields, values }]
    })
  return [
    { place: 'entry', of: 'Entry', fields: settings.entry, values: entry as unknown as Values },
    ofRule(entry.trigger, 'entry.trigger', 'Start a trade when'),
    ...entry.confirmations.map((use, index) =>
      ofRule(use, `entry.confirmations.${index}`, `Confirmation ${index + 1}`)
    ),
    {
      place: 'option',
      of: 'Option',
      fields: settings.option ?? [],
      values: config.option ?? {},
    },
    ...ofGroups('exits'),
    ...(exits.opposite.on ? [ofRule(exits.opposite, 'exits.opposite', 'Opposite signal')] : []),
    ...(exits.partial.on
      ? exits.partial.parts.map((values, index) => ({
          place: `exits.partial.parts.${index}`,
          of: `Partial exit, part ${index + 1}`,
          fields: settings.partial,
          values,
        }))
      : []),
    { place: 'quantity', of: 'Quantity', fields: settings.quantity, values: config.quantity },
    ...ofGroups('limits'),
    { place: 'times', of: 'Times', fields: settings.times, values: config.times },
  ]
}

/** Every number of a strategy that is missing or outside its limits. */
export function wrongNumbers(config: SetupConfig, settings: SetupSettings): Problem[] {
  return partsOf(config, settings).flatMap(({ place, of, fields, values }) =>
    fields.flatMap((setting) => {
      if (setting.kind !== 'number' || !applies(setting, values)) return []
      const words = numberProblem(values[setting.id], setting)
      if (!words) return []
      return [{ field: `${place}.${setting.id}`, name: `${of}, ${plainName(setting)}`, words }]
    })
  )
}

/** How many of these settings are not at their starting value, in words. */
export function changedNote(fields: Setting[], values: Values): string {
  const changed = fields.filter(
    (setting) => applies(setting, values) && values[setting.id] !== setting.default
  ).length
  return changed > 0 ? `${changed} changed` : ''
}

/** A strategy being changed, not yet saved. */
export interface StrategyDraft {
  name: string
  config: SetupConfig
}

export function isChanged(setup: SavedSetup, { name, config }: StrategyDraft): boolean {
  return name.trim() !== setup.name || JSON.stringify(config) !== JSON.stringify(setup.config)
}

/** The longest name a strategy can have. */
export const NAME_LENGTH = 60

/** A name no saved strategy has: "Copy of X", then "Copy of X 2". */
export function copyName(name: string, taken: string[]): string {
  const base = `Copy of ${name}`.slice(0, NAME_LENGTH - 5)
  let next = base
  for (let count = 2; taken.includes(next); count += 1) next = `${base} ${count}`
  return next
}

/** What a strategy enters on, such as "Opening range + Supertrend". */
export function signalOf({ entry }: SetupConfig, rules: RuleInfo[]): string {
  return [entry.trigger, ...entry.confirmations]
    .map((use) => rules.find((rule) => rule.id === use.rule)?.label ?? use.rule)
    .join(' + ')
}
