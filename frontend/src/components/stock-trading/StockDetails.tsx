import { useQuery } from '@tanstack/react-query'
import { CandlestickChart } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { type Hold, type StockDetails, stockTradingApi } from '@/api/stock-trading'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { StockWatch } from '@/components/trade-desk/StockWatch'
import { Button } from '@/components/ui/button'
import { KeyValueList } from '@/components/ui/key-value-list'
import { Spinner } from '@/components/ui/page-loader'
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from '@/components/ui/sheet'
import { MICRO } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { chartHref } from '@/lib/trading/chartLink'
import { cn } from '@/lib/utils'
import { KINDS_OF } from './holds'

const CRORE = 10_000_000
const whole = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 })
const two = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 2 })
const longDate = new Intl.DateTimeFormat('en-IN', {
  day: 'numeric',
  month: 'short',
  year: 'numeric',
  timeZone: 'UTC',
})

const dateOf = (day: string) => longDate.format(new Date(day))
const plain = (value: number | null) => (value === null ? null : two.format(value))
const crore = (value: number | null) => (value === null ? null : whole.format(value / CRORE))

function Part({
  title,
  items,
}: {
  title: string
  items: Parameters<typeof KeyValueList>[0]['items']
}) {
  return (
    <section aria-label={title}>
      <h3 className={MICRO}>{title}</h3>
      <KeyValueList items={items} />
    </section>
  )
}

function Details({ details }: { details: StockDetails }) {
  const { nse, chart, company } = details
  return (
    <>
      {nse ? (
        <Part
          title={`NSE, ${dateOf(nse.date)}`}
          items={[
            { label: 'Close', value: plain(nse.close) },
            { label: 'Close before', value: plain(nse.previous_close) },
            { label: 'Volume', value: whole.format(nse.volume) },
            {
              label: '30-day average volume',
              value: nse.average_volume === null ? null : whole.format(nse.average_volume),
            },
            { label: 'Average traded value (crore)', value: crore(nse.average_traded_value) },
            {
              label: 'Delivered',
              value: nse.delivery_pct === null ? null : `${nse.delivery_pct}%`,
            },
            { label: '52-week high', value: plain(nse.high_52w) },
            { label: '52-week low', value: plain(nse.low_52w) },
            { label: 'Market cap (crore)', value: crore(nse.market_cap) },
            ...nse.events.map((event) => ({
              label: event.purpose,
              value: dateOf(event.date),
            })),
          ]}
        />
      ) : (
        <p className="text-text-2 text-sm">NSE's figures for this stock are not loaded.</p>
      )}
      {chart ? (
        <Part
          title={`Daily chart, ${dateOf(chart.date)}`}
          items={[
            ...chart.averages.map(({ days, value }) => ({
              label: `${days}-day average`,
              value: plain(value),
            })),
            { label: 'RSI (14)', value: plain(chart.rsi) },
            {
              label: 'Supertrend (10, 3)',
              value: chart.supertrend_up === null ? null : chart.supertrend_up ? 'Up' : 'Down',
              tone: chart.supertrend_up === null ? 'neutral' : chart.supertrend_up ? 'buy' : 'sell',
              mono: false,
            },
          ]}
        />
      ) : (
        <p className="text-text-2 text-sm">{details.chart_problem}</p>
      )}
      {company.length > 0 ? (
        <Part
          title="Your company figures"
          items={company.map(({ name, value }) => ({ label: name, value: two.format(value) }))}
        />
      ) : (
        <p className="text-text-2 text-sm">
          Upload a company figures file in Settings, under Data, to see P/E and other figures.
        </p>
      )}
    </>
  )
}

/** The day whose chart stands above a stock's figures; null for today. */
export interface ChartDay {
  day: string | null
}

/** A stock's name that opens its chart and what is known about it. */
export function StockDetailsButton({
  stock: { symbol, hold },
  chart,
}: {
  stock: { symbol: string; hold: Hold }
  chart?: ChartDay
}) {
  const [open, setOpen] = useState(false)
  const query = useQuery({
    queryKey: ['stock-trading', 'details', symbol],
    queryFn: () => stockTradingApi.details(symbol),
    enabled: open,
  })
  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger
        className="focus-visible:outline-ring block font-medium underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2"
        aria-label={`Details of ${symbol}`}
      >
        {symbol}
      </SheetTrigger>
      <SheetContent
        className={cn('w-full overflow-y-auto pb-6', chart ? 'sm:max-w-4xl' : 'sm:max-w-md')}
      >
        <SheetHeader>
          <SheetTitle>{symbol}</SheetTitle>
          <SheetDescription>{query.data?.nse?.name ?? 'What is known about it'}</SheetDescription>
          <Button variant="outline" className={cn(BAND_BUTTON, 'self-start')} asChild>
            {/* A tab of its own, so the day stays open beside it. */}
            <Link to={chartHref(symbol, 'NSE')} target="_blank">
              <CandlestickChart aria-hidden />
              Open full chart
            </Link>
          </Button>
        </SheetHeader>
        {chart ? <StockWatch symbol={symbol} kinds={KINDS_OF[hold]} day={chart.day} /> : null}
        <div className="flex flex-col gap-5 px-4">
          {query.isError ? (
            <p role="alert" className="text-sm">
              {wordsOf(query.error, 'The details could not be loaded. Try again.')}
            </p>
          ) : null}
          {query.isFetching && !query.data ? (
            <p className="text-text-2 flex items-center gap-2 text-sm">
              <Spinner />
              Loading
            </p>
          ) : null}
          {query.data ? <Details details={query.data} /> : null}
        </div>
      </SheetContent>
    </Sheet>
  )
}
