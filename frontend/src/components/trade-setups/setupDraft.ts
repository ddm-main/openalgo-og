import type { RuleInfo, RuleUse, Setting, SetupConfig, Values } from '@/api/trade-setups'

export function startingValues(fields: Setting[]): Values {
  return Object.fromEntries(fields.map((setting) => [setting.id, setting.default]))
}

/** A rule at its starting values. */
export function startingRule(rule: RuleInfo): RuleUse {
  return { rule: rule.id, values: startingValues(rule.fields) }
}

/** Whether any number of a setup is still empty. */
export function hasEmptyNumber(value: unknown): boolean {
  if (value === null) return true
  return typeof value === 'object' && Object.values(value).some(hasEmptyNumber)
}

export function sameSetup(one: SetupConfig, other: SetupConfig): boolean {
  return JSON.stringify(one) === JSON.stringify(other)
}
