import type { DeskEvent } from '@/api/trade-desk'
import { Section } from '@/components/stock-trading/Section'
import { INSET } from '@/lib/classes'
import { cn } from '@/lib/utils'
import { timeText } from './format'

const TONES: Record<string, string> = { problem: 'text-loss' }

export function DeskEvents({ events }: { events: DeskEvent[] }) {
  return (
    <Section title="What happened today">
      <ul aria-label="What happened today" className="max-h-96 overflow-y-auto py-1">
        {events.map((event) => (
          <li key={event.id} className={cn('flex gap-4 py-1 text-sm', INSET)}>
            <time dateTime={event.at} className="text-text-2 w-20 shrink-0">
              {timeText(event.at)}
            </time>
            <span className={cn('min-w-0', TONES[event.tone])}>{event.text}</span>
          </li>
        ))}
      </ul>
    </Section>
  )
}
