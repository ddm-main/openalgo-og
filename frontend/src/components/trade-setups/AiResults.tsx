import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import {
  type AiResults as Answers,
  DESK_KEY,
  FRESH_KEY,
  type TradeMode,
  tradeDeskApi,
} from '@/api/trade-desk'
import { BOOK_TABLE } from '@/components/books-a/bookStyles'
import { fullDayText } from '@/components/stock-trading/dates'
import { type BandFigure, FigureBand, Money, Won } from '@/components/stock-trading/FigureBand'
import { Problem, Section } from '@/components/stock-trading/Section'
import { dayTimeText } from '@/components/trade-desk/format'
import { Segmented } from '@/components/ui/segmented'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { INSET, MISSING } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'

const MODES = [
  { value: 'sandbox', label: 'Sandbox' },
  { value: 'live', label: 'Live' },
]
const ANSWERS: Record<Answers['newest'][number]['answer'], string> = {
  take: 'Agreed',
  smaller: 'Half the size',
  skip: 'Refused',
  none: 'No answer, so not traded',
}

function figuresOf({ checked, unchecked, refused }: Answers): BandFigure[] {
  const made = (label: string, { trades, wins, net }: Answers['checked']): BandFigure => ({
    label,
    value: <Money value={trades > 0 ? net : null} />,
    note: trades > 0 ? <Won wins={wins} trades={trades} /> : 'No trades yet',
  })
  const waiting = refused.count - refused.trades
  return [
    made('Trades the AI checked', checked),
    made('Trades without it', unchecked),
    {
      ...made('Refused trades would have made', refused),
      note:
        refused.count === 0
          ? 'It refused none'
          : `${refused.count} refused${waiting > 0 ? `, ${waiting} not worked out` : ''}`,
    },
  ]
}

/** Whether the AI check helps this strategy. Nothing shows until it was asked once. */
export function AiResults({ setupId }: { setupId: number }) {
  const [mode, setMode] = useState<TradeMode>('sandbox')
  const { data, error } = useQuery({
    queryKey: [...DESK_KEY, 'opinions', setupId, mode],
    queryFn: () => tradeDeskApi.opinions(setupId, mode),
  })
  if (error) {
    return (
      <Problem>
        {wordsOf(error, "The AI check's answers could not be loaded. Reload the page.")}
      </Problem>
    )
  }
  // The other mode is offered only while this one is looked at, so an empty one stays open.
  if (!data || (data.newest.length === 0 && mode === 'sandbox')) return null
  return (
    <Section
      title="What the AI check did"
      detail={
        data.unanswered > 0
          ? `${data.unanswered} ${data.unanswered === 1 ? 'trade was' : 'trades were'} not opened because no AI answered.`
          : undefined
      }
      actions={
        <Segmented
          aria-label="AI check in"
          value={mode}
          options={MODES}
          onValueChange={(value) => setMode(value === 'live' ? 'live' : 'sandbox')}
        />
      }
    >
      <FigureBand label="The AI check" figures={figuresOf(data)} />
      {data.newest.length > 0 ? (
        <Table className={BOOK_TABLE} aria-label="Answers of the AI check">
          <TableHeader>
            <TableRow>
              <TableHead>Trade</TableHead>
              <TableHead>Answer</TableHead>
              <TableHead>Why</TableHead>
              <TableHead className="text-right">Would have made</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {data.newest.map((each) => (
              <TableRow key={each.id}>
                <TableCell>
                  {each.action === 'BUY' ? 'Buy' : 'Sell'} {each.symbol}
                  <span className="text-text-2 block text-xs">{dayTimeText(each.at)}</span>
                </TableCell>
                <TableCell>{ANSWERS[each.answer]}</TableCell>
                <TableCell className="min-w-56 whitespace-normal">
                  {each.reason}
                  {each.by ? <span className="text-text-2 block text-xs">{each.by}</span> : null}
                </TableCell>
                <TableCell className="text-right font-mono">
                  {each.would_have_made === null ? MISSING : <Money value={each.would_have_made} />}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      ) : null}
    </Section>
  )
}

/** What the strategy made in each round before the trader started fresh, the newest first. */
export function EarlierRounds({ setupId }: { setupId: number }) {
  const { data } = useQuery({ queryKey: FRESH_KEY, queryFn: tradeDeskApi.fresh })
  const rounds = (data?.rounds ?? []).flatMap(({ number, ended_at, strategies }) =>
    strategies
      .filter((each) => each.setup_id === setupId)
      .map((made) => ({ number, until: ended_at.slice(0, 10), made }))
  )
  if (rounds.length === 0) return null
  return (
    <Section title="Before you started fresh" detail="What it made in each earlier round.">
      <ul className={cn('flex flex-col gap-2 py-3 text-sm', INSET)}>
        {rounds.map(({ number, until, made }) => (
          <li key={number}>
            Round {number}, until {fullDayText(until)}: <Money value={made.net} />, {made.wins} of{' '}
            {made.trades} won
          </li>
        ))}
      </ul>
    </Section>
  )
}
