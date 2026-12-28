import type { PastTest } from '@/api/trade-setups'
import { NativeSelect } from '@/components/ui/native-select'
import { FIELD } from './SettingField'

const SHOWN = {
  done: 'Finished tests',
  played: 'Days played',
  unfinished: 'Stopped or not finished',
} as const

export type Shown = keyof typeof SHOWN

export function groupOf({ request, status }: PastTest): Shown {
  if (status !== 'done') return 'unfinished'
  return request.replay ? 'played' : 'done'
}

/** Which tests the table shows. Offers only the groups that hold one. */
export function TestFilter({
  tests,
  shown,
  onShown,
}: {
  tests: PastTest[]
  shown: Shown
  onShown: (shown: Shown) => void
}) {
  const counts = new Map<Shown, number>()
  for (const test of tests) counts.set(groupOf(test), (counts.get(groupOf(test)) ?? 0) + 1)
  return (
    <NativeSelect
      aria-label="Show"
      className={FIELD}
      value={shown}
      onChange={(event) => onShown(event.target.value as Shown)}
    >
      {(Object.keys(SHOWN) as Shown[]).map((group) =>
        counts.has(group) || group === shown ? (
          <option key={group} value={group}>
            {SHOWN[group]} ({counts.get(group) ?? 0})
          </option>
        ) : null
      )}
    </NativeSelect>
  )
}
