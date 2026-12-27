import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ListFilter } from 'lucide-react'
import { useState } from 'react'
import {
  DAYS_KEY,
  type DayList,
  type DayStock,
  type ListKind,
  type StockDay,
  type StockTradingState,
  stockTradingApi,
} from '@/api/stock-trading'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { timeText } from '@/components/trade-desk/format'
import { Button } from '@/components/ui/button'
import { EmptyState } from '@/components/ui/empty-state'
import { Progress } from '@/components/ui/progress'
import { Segmented } from '@/components/ui/segmented'
import { INSET, MISSING } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { showToast } from '@/utils/toast'
import { DownloadButton } from './DownloadButton'
import { saveStocks } from './downloads'
import { Money } from './FigureBand'
import { LIST_WORDS } from './listWords'
import { Problem, Section } from './Section'
import { ByTheClose, type StockColumn, StockTable } from './StockTable'
import type { Counted } from './useDayTrades'

function listDetail(kind: ListKind, list: DayList): string {
  const missed = list.not_checked > 0 ? ` ${list.not_checked} ${LIST_WORDS[kind].missed}.` : ''
  if (list.made_later) {
    return `Worked out afterwards from that day's prices, with the filters saved at that time.${missed}`
  }
  if (!list.scanned_at || !list.checked_at) return ''
  return kind === 'swing'
    ? `Made at ${timeText(list.scanned_at)} from the last closing prices, the strongest first.${missed}`
    : `Scanned at ${timeText(list.scanned_at)}, last checked at ${timeText(list.checked_at)}.${missed}`
}

/** The day's stocks: what was listed, and what trading them made. */
export function DayStocks({
  kind,
  list,
  isToday,
  trades,
}: {
  kind: ListKind
  list: DayList
  isToday: boolean
  trades: Counted[]
}) {
  const queryClient = useQueryClient()
  const [shown, setShown] = useState('all')
  const setRemoved = useMutation({
    mutationFn: (stock: DayStock) => stockTradingApi.setRemoved(kind, stock.id, !stock.removed),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: DAYS_KEY }),
    onError: (error) =>
      showToast.error(wordsOf(error, 'The list could not be changed. Try again.')),
  })
  const own = (stock: DayStock) => trades.filter((trade) => trade.symbol === stock.symbol)
  const traded = list.stocks.filter((stock) => own(stock).length > 0)
  const stocks =
    shown === 'traded'
      ? traded
      : shown === 'not'
        ? list.stocks.filter((stock) => !traded.includes(stock))
        : list.stocks
  const columns: StockColumn<DayStock>[] = []
  // A swing list is made at one moment, which stands above it.
  if (kind === 'stock') {
    columns.push({
      title: 'Listed at',
      of: (stock) => <span className="font-mono">{timeText(stock.joined_at)}</span>,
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
      title: 'Trades',
      right: true,
      of: (stock) => <span className="font-mono">{own(stock).length || MISSING}</span>,
    })
    columns.push({
      title: 'Profit',
      right: true,
      of: (stock) => (
        <span className="font-mono">
          <Money
            value={own(stock).length ? own(stock).reduce((sum, trade) => sum + trade.net, 0) : null}
          />
        </span>
      ),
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
  return (
    <Section
      title="Stocks"
      detail={listDetail(kind, list)}
      actions={
        <>
          {traded.length > 0 ? (
            <Segmented
              aria-label="Stocks to show"
              value={shown}
              options={[
                { value: 'all', label: `All ${list.stocks.length}` },
                { value: 'traded', label: `Traded ${traded.length}` },
                { value: 'not', label: `Not traded ${list.stocks.length - traded.length}` },
              ]}
              onValueChange={setShown}
            />
          ) : null}
          {list.stocks.length > 0 ? (
            <DownloadButton
              what="the stocks"
              onSave={() =>
                saveStocks(
                  `${kind === 'swing' ? 'swing' : 'intraday'}-stocks-${list.trade_date}`,
                  list,
                  trades
                )
              }
            />
          ) : null}
        </>
      }
    >
      {list.problem ? <Problem>{list.problem}</Problem> : null}
      {stocks.length > 0 ? (
        <StockTable
          stocks={stocks}
          label="Stocks"
          isMuted={(stock) => stock.removed}
          columns={columns}
        />
      ) : list.scanned_at ? (
        <EmptyState icon={ListFilter} title="No stock passed your filters" />
      ) : null}
    </Section>
  )
}

/** What a day without a list offers: making it now, or working it out from past prices. */
export function NoList({
  kind,
  state,
  day,
}: {
  kind: ListKind
  state: StockTradingState
  day: StockDay
}) {
  const queryClient = useQueryClient()
  const words = LIST_WORDS[kind]
  const make = useMutation({
    mutationFn: () => stockTradingApi.makeList(kind, day.date),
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
  if (day.date === state.today) {
    return (
      <EmptyState
        icon={ListFilter}
        title="No list yet today"
        description={
          !state.trading_day
            ? 'The market is closed today.'
            : !state.enabled
              ? words.off
              : kind === 'swing'
                ? 'The list is made at 8:00 am.'
                : `The scan runs at ${state.config.scan_time}.`
        }
      />
    )
  }
  return (
    <>
      {day.making?.problem && day.making.date === day.date ? (
        <Problem>{day.making.problem}</Problem>
      ) : null}
      <EmptyState
        icon={ListFilter}
        title={words.noList}
        description={words.howFound}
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
