import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ListFilter } from 'lucide-react'
import { type ReactNode, useState } from 'react'
import {
  DAYS_KEY,
  type DayList,
  type DayStock,
  STOCK_TRADING_KEY,
  type StockDay,
  type StockTradingState,
  stockTradingApi,
} from '@/api/stock-trading'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { timeText } from '@/components/trade-desk/format'
import { Button } from '@/components/ui/button'
import { EmptyState } from '@/components/ui/empty-state'
import { NativeSelect } from '@/components/ui/native-select'
import { Progress } from '@/components/ui/progress'
import { Segmented } from '@/components/ui/segmented'
import { INSET, MISSING } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { showToast } from '@/utils/toast'
import { DownloadButton } from './DownloadButton'
import { saveStocks } from './downloads'
import { Money } from './FigureBand'
import { Problem, Section } from './Section'
import { SortMenu } from './SortMenu'
import { ByTheClose, type StockColumn, StockTable } from './StockTable'
import { type StockSort, sortStocks } from './stockSort'
import type { Counted } from './useDayTrades'

/** Whether any stocks were looked for on the day. */
export const isMade = (list: DayList | null | undefined): list is DayList =>
  Boolean(list && (list.scanned_at || list.swing_at || list.problems.length > 0))

function listDetail(list: DayList, scanTime: string): string {
  if (list.made_later) {
    return "Worked out afterwards from that day's prices, with the filters saved at that time."
  }
  const words = []
  if (list.scanned_at && list.checked_at) {
    words.push(`Scanned at ${timeText(list.scanned_at)}, updated at ${timeText(list.checked_at)}.`)
  } else if (scanTime) {
    words.push(`Stocks for the same day are found at ${scanTime}.`)
  }
  if (list.swing_at) words.push(`Swing stocks found at ${timeText(list.swing_at)}.`)
  if (list.not_checked > 0) words.push(`${list.not_checked} had no price.`)
  return words.join(' ')
}

const HOLDS = [
  { value: 'all', label: 'All' },
  { value: 'day', label: 'Same day' },
  { value: 'swing', label: 'Swing' },
]

/** The day's stocks: what each can be traded for, and what became of it. */
export function DayStocks({
  list,
  isToday,
  scanTime = '',
  trades,
  nowOf,
  orderOf,
}: {
  list: DayList
  isToday: boolean
  /** When today's scan runs, while it has not. */
  scanTime?: string
  trades: Counted[]
  /** What is happening with a stock now. Today only. */
  nowOf?: (stock: DayStock) => ReactNode
  /** The button that trades a listed stock by hand. While the market is open. */
  orderOf?: (stock: DayStock) => ReactNode
}) {
  const queryClient = useQueryClient()
  const [hold, setHold] = useState('all')
  const [shown, setShown] = useState('all')
  const [sort, setSort] = useState<StockSort | null>(null)
  const setRemoved = useMutation({
    mutationFn: (stock: DayStock) => stockTradingApi.setRemoved(stock.symbol, !stock.removed),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: DAYS_KEY }),
    onError: (error) =>
      showToast.error(wordsOf(error, 'The list could not be changed. Try again.')),
  })
  const own = (stock: DayStock) => trades.filter((trade) => trade.symbol === stock.symbol)
  const isFor = (stock: DayStock, value: string) =>
    value === 'all' || stock.hold === value || stock.hold === 'both'
  const wanted = list.stocks.filter((stock) => isFor(stock, hold))
  const removed = wanted.filter((stock) => stock.removed)
  const listed = wanted.filter((stock) => !stock.removed)
  const groups = [
    { value: 'all', label: 'On the list', stocks: listed },
    { value: 'traded', label: 'Traded', stocks: wanted.filter((stock) => own(stock).length > 0) },
    { value: 'not', label: 'Not traded', stocks: listed.filter((stock) => !own(stock).length) },
    { value: 'removed', label: 'Removed', stocks: removed },
  ].filter(({ value, stocks }) =>
    value === 'not' ? trades.length > 0 : value === 'all' || stocks.length > 0
  )
  // A group can empty while it is shown, such as when its last stock is put back.
  const group = groups.find(({ value }) => value === shown) ?? groups[0]
  const { stocks } = group
  const columns: StockColumn<DayStock>[] = []
  if (nowOf) columns.push({ title: 'Now', early: true, of: nowOf })
  columns.push({
    title: 'Listed at',
    sort: 'joined_at',
    of: (stock) => <span className="font-mono">{timeText(stock.joined_at)}</span>,
  })
  if (stocks.some((stock) => stock.removed_at && stock.removed)) {
    columns.push({
      title: 'Removed at',
      of: (stock) =>
        stock.removed_at ? (
          <span className="font-mono">{timeText(stock.removed_at)}</span>
        ) : (
          'By you'
        ),
    })
  }
  if (list.stocks.some((stock) => stock.day_close !== null)) {
    columns.push({
      title: 'Move to close',
      right: true,
      of: (stock) => <ByTheClose stock={stock} close={stock.day_close} />,
    })
  }
  if (trades.length > 0) {
    columns.push({
      title: 'Profit',
      early: true,
      right: true,
      of: (stock) => {
        const made = own(stock)
        if (made.length === 0) return MISSING
        return (
          <span className="font-mono">
            <Money value={made.reduce((sum, trade) => sum + trade.net, 0)} />
            <span className="text-text-3 block text-xs">
              {made.length} {made.length === 1 ? 'trade' : 'trades'}
            </span>
          </span>
        )
      },
    })
  }
  if (orderOf) {
    columns.push({
      title: 'Trade by hand',
      hidden: true,
      early: true,
      of: (stock) => (stock.removed ? null : orderOf(stock)),
    })
  }
  if (isToday) {
    columns.push({
      title: 'Remove or put back',
      hidden: true,
      right: true,
      of: (stock) => (
        <Button
          variant="outline"
          size="sm"
          aria-label={`${stock.removed ? 'Put back' : 'Remove'} ${stock.symbol}`}
          disabled={setRemoved.isPending}
          onClick={() => setRemoved.mutate(stock)}
        >
          {stock.removed ? 'Put back' : 'Remove'}
        </Button>
      ),
    })
  }
  const onList = list.stocks.filter((stock) => !stock.removed)
  return (
    <Section
      title="Stocks"
      detail={listDetail(list, scanTime)}
      actions={
        list.stocks.length > 0 ? (
          <>
            <Segmented
              aria-label="Stocks for"
              value={hold}
              options={HOLDS.map(({ value, label }) => ({
                value,
                label: `${label} ${onList.filter((stock) => isFor(stock, value)).length}`,
              }))}
              onValueChange={setHold}
            />
            {groups.length > 1 ? (
              <NativeSelect
                aria-label="Stocks to show"
                className="h-11 w-auto md:h-9 xl:h-8"
                value={group.value}
                onChange={(event) => setShown(event.target.value)}
              >
                {groups.map(({ value, label, stocks: { length } }) => (
                  <option key={value} value={value}>
                    {label} {length}
                  </option>
                ))}
              </NativeSelect>
            ) : null}
            {stocks.length > 1 ? <SortMenu sort={sort} onChange={setSort} /> : null}
            <DownloadButton
              what="the stocks"
              onSave={() => saveStocks(`stocks-${list.trade_date}`, list, trades)}
            />
          </>
        ) : null
      }
    >
      {list.problems.map((words) => (
        <Problem key={words}>{words}</Problem>
      ))}
      {stocks.length > 0 ? (
        <StockTable
          stocks={sortStocks(stocks, sort)}
          sorting={{ sort, onSort: setSort }}
          label="Stocks"
          isMuted={(stock) => stock.removed}
          columns={columns}
          chart={{ day: isToday ? null : list.trade_date }}
        />
      ) : list.stocks.length > 0 ? (
        <EmptyState
          icon={ListFilter}
          title="No stock is here now"
          description="Choose All, or another list above, to see the day's other stocks."
        />
      ) : list.scanned_at ? (
        <EmptyState
          icon={ListFilter}
          title="No stock passed your filters"
          description="To see more stocks, open Settings and lower a number or turn a filter off."
        />
      ) : null}
    </Section>
  )
}

/** Today before any stock was looked for. */
function NoListToday({ state }: { state: StockTradingState }) {
  const queryClient = useQueryClient()
  const daily = useMutation({
    mutationFn: () => stockTradingApi.save(state.configs, true),
    onSuccess: () => {
      showToast.success('Stocks are now found every trading day.')
      return queryClient.invalidateQueries({ queryKey: STOCK_TRADING_KEY })
    },
    onError: (error) => showToast.error(wordsOf(error, 'This could not be turned on. Try again.')),
  })
  if (!state.trading_day) {
    return (
      <EmptyState
        icon={ListFilter}
        title="The market is closed today"
        description="Choose a past day in the calendar to see its stocks."
      />
    )
  }
  return (
    <EmptyState
      icon={ListFilter}
      title="No stocks yet today"
      description={
        state.enabled
          ? `Swing stocks are found at 8:00 am, and stocks for the same day at ${state.configs.stock.scan_time}, while OpenAlgo is running.`
          : 'Press Scan now to find them, or have them found every trading day.'
      }
      action={
        state.enabled ? null : (
          <Button
            variant="outline"
            className={BAND_BUTTON}
            disabled={daily.isPending}
            onClick={() => daily.mutate()}
          >
            Find stocks every trading day
          </Button>
        )
      }
    />
  )
}

/** What a day without stocks offers: how today's are found, or working them out from past prices. */
export function NoList({ state, day }: { state: StockTradingState; day: StockDay }) {
  const queryClient = useQueryClient()
  const make = useMutation({
    mutationFn: () => stockTradingApi.makeList(day.date),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: DAYS_KEY }),
    onError: (error) =>
      showToast.error(wordsOf(error, 'The list could not be started. Try again.')),
  })
  const making = day.making?.problem ? null : day.making
  if (making?.date === day.date) {
    return (
      <Section
        title="Finding that day's stocks"
        detail={`${making.stage}.${making.total > 0 ? ` ${making.done} of ${making.total} stocks.` : ''} You can leave this page.`}
      >
        <div className={cn('py-3', INSET)}>
          <Progress
            aria-label="Stocks looked at"
            tone="accent"
            value={making.total > 0 ? making.done : undefined}
            max={making.total || 100}
          />
        </div>
      </Section>
    )
  }
  if (day.date === state.today) return <NoListToday state={state} />
  return (
    <>
      {day.making?.problem && day.making.date === day.date ? (
        <Problem>{day.making.problem}</Problem>
      ) : null}
      <EmptyState
        icon={ListFilter}
        title="No stocks were found on this day"
        description="OpenAlgo can work out which stocks your filters would have listed, from the real prices of that day."
        action={
          <Button
            className={BAND_BUTTON}
            disabled={make.isPending || making !== null}
            onClick={() => make.mutate()}
          >
            Find that day's stocks
          </Button>
        }
      />
    </>
  )
}
