import type {
  RuleInfo,
  RuleUse,
  SavedSetup,
  Setting,
  SetupConfig,
  Values,
} from '@/api/trade-setups'

export function startingValues(fields: Setting[]): Values {
  return Object.fromEntries(fields.map((setting) => [setting.id, setting.default]))
}

/** A rule at its starting values. */
export function startingRule(rule: RuleInfo): RuleUse {
  return { rule: rule.id, values: startingValues(rule.fields) }
}

/** Whether any number of a strategy is still empty. */
export function hasEmptyNumber(value: unknown): boolean {
  if (value === null) return true
  return typeof value === 'object' && Object.values(value).some(hasEmptyNumber)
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
