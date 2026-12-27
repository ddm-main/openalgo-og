import type { SetupKind } from '@/api/trade-setups'
import { Segmented } from '@/components/ui/segmented'

const KINDS = [
  { value: 'stock', label: 'Intraday' },
  { value: 'swing', label: 'Swing' },
]

/** Intraday or swing strategies. */
export function KindSwitch({
  kind,
  onKind,
}: {
  kind: SetupKind
  onKind: (kind: SetupKind) => void
}) {
  return (
    <Segmented
      aria-label="Kind of strategy"
      className="inline-flex"
      value={kind}
      options={KINDS}
      onValueChange={(value) => onKind(value === 'swing' ? 'swing' : 'stock')}
    />
  )
}
