import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from '@/components/ui/sheet'
import { StrategyWatch } from './StockWatch'

const istDay = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' })

/** A traded symbol that opens the strategy's chart of the day it was traded on. */
export function ChartSheet({
  symbol,
  signalSymbol,
  setupId,
  setupName,
  at,
}: {
  symbol: string
  /** Where the signals come from: the symbol itself, or an option's index. */
  signalSymbol: string
  setupId: number
  setupName: string
  /** A moment of the day to show; null for today. */
  at: Date | null
}) {
  const day = at && istDay.format(at)
  return (
    <Sheet>
      <SheetTrigger
        className="focus-visible:outline-ring block font-medium underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2"
        aria-label={`Chart of ${symbol}`}
      >
        {symbol}
      </SheetTrigger>
      <SheetContent className="w-full overflow-y-auto pb-6 sm:max-w-4xl">
        <SheetHeader>
          <SheetTitle>{signalSymbol}</SheetTitle>
          <SheetDescription>{setupName}</SheetDescription>
        </SheetHeader>
        <StrategyWatch
          setupId={setupId}
          symbol={signalSymbol}
          day={day === istDay.format(new Date()) ? null : day}
        />
      </SheetContent>
    </Sheet>
  )
}
