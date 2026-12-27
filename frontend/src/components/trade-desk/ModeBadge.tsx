import type { TradeMode } from '@/api/trade-desk'
import { Badge } from '@/components/ui/badge'

export function ModeBadge({ mode }: { mode: TradeMode }) {
  return (
    <Badge variant={mode === 'live' ? 'warning' : 'secondary'}>
      {mode === 'live' ? 'Live' : 'Sandbox'}
    </Badge>
  )
}
