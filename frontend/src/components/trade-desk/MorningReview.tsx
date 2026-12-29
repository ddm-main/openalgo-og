import { useQuery } from '@tanstack/react-query'
import { REVIEW_KEY, type ReviewRow, tradeDeskApi } from '@/api/trade-desk'
import { BAND_BUTTON, BOOK_TABLE } from '@/components/books-a/bookStyles'
import { Problem, Section } from '@/components/stock-trading/Section'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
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
import { dayTimeText, priceText, timeText } from './format'
import { ModeBadge } from './ModeBadge'
import { useDeskAction } from './useDeskAction'

const dayOf = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' })

const ADVICE = {
  exit: { words: 'Exit', variant: 'loss' },
  keep: { words: 'Keep', variant: 'profit' },
  unknown: { words: 'Not judged', variant: 'secondary' },
} as const

/** Whether a time is on this day in India. An older review says nothing about today's login. */
const isToday = (iso: string) => dayOf.format(new Date(iso)) === dayOf.format(new Date())

const price = (value: number | null) => (value === null ? MISSING : priceText(value))

function ReviewTable({ rows }: { rows: ReviewRow[] }) {
  return (
    <Table className={BOOK_TABLE} aria-label="Morning review">
      <TableHeader>
        <TableRow>
          <TableHead>Symbol</TableHead>
          <TableHead>Mode</TableHead>
          <TableHead className="text-right">Quantity</TableHead>
          <TableHead className="text-right">Average price</TableHead>
          <TableHead className="text-right">Price then</TableHead>
          <TableHead>Your rules say</TableHead>
          <TableHead>Why</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((row) => (
          <TableRow key={`${row.mode}-${row.exchange}-${row.symbol}-${row.product}`}>
            <TableCell className="font-medium">{row.symbol}</TableCell>
            <TableCell>
              <ModeBadge mode={row.mode} />
            </TableCell>
            <TableCell className="text-right font-mono">{row.quantity}</TableCell>
            <TableCell className="text-right font-mono">{price(row.average)}</TableCell>
            <TableCell className="text-right font-mono">{price(row.price)}</TableCell>
            <TableCell>
              <Badge variant={ADVICE[row.advice].variant}>{ADVICE[row.advice].words}</Badge>
            </TableCell>
            <TableCell className="min-w-56 whitespace-normal">{row.reason}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

/** The last look at every position held, with what the trader's rules say. */
export function MorningReview() {
  const query = useQuery({
    queryKey: REVIEW_KEY,
    queryFn: tradeDeskApi.review,
    refetchInterval: 15_000,
  })
  const again = useDeskAction(() => tradeDeskApi.startReview(), {
    said: 'Looking at every position. It takes about a second for each stock.',
    fallback: 'The review could not start. Try again.',
  })
  const review = query.data
  return (
    <Section
      title="Morning review"
      detail={
        review
          ? `Last done ${dayTimeText(review.at)}. Your own shares are marked by their daily trend, and trades made here by their stop loss and target.`
          : 'At 9:20 every position you hold is looked at, and marked keep or exit by your rules.'
      }
      actions={
        <Button
          variant="outline"
          className={BAND_BUTTON}
          disabled={again.isPending}
          onClick={() => again.mutate()}
        >
          Look now
        </Button>
      }
    >
      {query.isError ? (
        <Problem>
          {wordsOf(query.error, 'The review could not be loaded. Reload the page.')}
        </Problem>
      ) : null}
      {review?.unread.length && isToday(review.at) ? (
        <Problem>
          Positions in{' '}
          {review.unread.map((mode) => (mode === 'live' ? 'Live' : 'Sandbox')).join(' and ')} could
          not be read at {timeText(review.at)}. If your broker is logged in, press Look now. It also
          looks again by itself every 5 minutes until the market closes.
        </Problem>
      ) : null}
      {review && review.rows.length > 0 ? <ReviewTable rows={review.rows} /> : null}
      {review && review.rows.length === 0 && review.unread.length === 0 ? (
        <p className={cn('text-text-2 py-3 text-sm', INSET)}>You held no positions.</p>
      ) : null}
    </Section>
  )
}
