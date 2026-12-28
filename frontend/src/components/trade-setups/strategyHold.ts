import type { SetupConfig, SetupKind } from '@/api/trade-setups'

/** How long a strategy holds a trade. */
export type StrategyHold = 'day' | 'keep' | 'swing'

export const HOLDS: Record<StrategyHold, string> = {
  day: 'Same day',
  keep: 'Same day, keep winners',
  swing: 'For some days',
}

const keepOf = ({ exits }: SetupConfig) => exits.keep as { on: boolean } | undefined

export const holdOf = (kind: SetupKind, config: SetupConfig): StrategyHold =>
  kind === 'swing' ? 'swing' : keepOf(config)?.on ? 'keep' : 'day'

/** The settings with a winning trade kept for swing at the end of the day, or closed. */
export const withKeep = (config: SetupConfig, on: boolean): SetupConfig => ({
  ...config,
  exits: { ...config.exits, keep: { ...keepOf(config), on } },
})

/** Where the past tests of a kind of strategy are. */
export const testsPath = (kind: SetupKind): string =>
  kind === 'option' ? '/option-trading/past-tests' : '/stock-trading/past-tests'
