import { ChevronRight, CirclePlay } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import type { Desk } from '@/api/trade-desk'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { type BandFigure, FigureBand, Money, Won } from '@/components/stock-trading/FigureBand'
import { Problem, Section } from '@/components/stock-trading/Section'
import { isAbout } from '@/components/stock-trading/stockNow'
import { Button } from '@/components/ui/button'
import { INSET, RULE_LINE } from '@/lib/classes'
import { cn } from '@/lib/utils'
import { DeskEvents } from './DeskEvents'
import { MorningReview } from './MorningReview'
import { DAY_ENDS } from './words'

/** What stops a strategy today, one line each, so nothing has to be searched for. */
function problemsOf({ runs, events, open, closed }: Desk): string[] {
  const stopped = runs.flatMap((run) =>
    run.blocked
      ? [`${run.name}: ${run.note}`]
      : run.ended
        ? [
            `${run.name} opens no more trades today. Its limit was reached: ${DAY_ENDS[run.ended] ?? run.ended}.`,
          ]
        : []
  )
  const held = new Set(open.map((trade) => trade.signal_symbol))
  // What was wrong with a trade ends with that trade.
  const done = closed.map((trade) => trade.signal_symbol).filter((symbol) => !held.has(symbol))
  const said = events
    .filter(({ tone, text }) => tone === 'problem' && !done.some((symbol) => isAbout(text, symbol)))
    .map((event) => event.text)
  // The newest two; the rest stay under What happened.
  return [...new Set([...stopped, ...said.slice(0, 2)])]
}

/** Practice money and real money are never added up together. */
function figuresOf({ runs, open, closed }: Desk): BandFigure[] {
  const total = (mode: 'sandbox' | 'live') => {
    // The trades on the page, so those of a strategy stopped today still count.
    const own = [...open, ...closed].filter((trade) => trade.mode === mode)
    return own.length > 0 || runs.some((run) => run.mode === mode)
      ? own.reduce((sum, trade) => sum + trade.money, 0)
      : null
  }
  const figures: BandFigure[] = [
    { label: 'Strategies running', value: new Set(runs.map((run) => run.setup_id)).size },
    { label: 'Open trades', value: open.length },
    {
      label: 'Trades won',
      value: <Won wins={closed.filter((trade) => trade.money > 0).length} trades={closed.length} />,
    },
    { label: 'Sandbox profit', value: <Money value={total('sandbox')} /> },
  ]
  if (total('live') !== null) {
    figures.push({ label: 'Live profit', value: <Money value={total('live')} /> })
  }
  return figures
}

/** Today's figures, what keeps a strategy from trading, and where to start one. */
export function TodayInShort({
  desk,
  section,
  first,
}: {
  desk: Desk
  section: 'stock' | 'option'
  /** The section's own figures, before the ones both have. */
  first: BandFigure[]
}) {
  return (
    <>
      <FigureBand label="Today in short" figures={[...first, ...figuresOf(desk)]} />
      {problemsOf(desk).map((words) => (
        <Problem key={words}>{words}</Problem>
      ))}
      {desk.runs.length === 0 ? (
        <Section
          title="No strategy is running"
          detail={`Start one in Sandbox to trade ${section === 'stock' ? 'these stocks' : 'options'} with practice money.`}
          actions={
            <Button variant="outline" className={BAND_BUTTON} asChild>
              <Link to={`/${section}-trading/strategies`}>
                <CirclePlay aria-hidden />
                Open Strategies
              </Link>
            </Button>
          }
        />
      ) : null}
    </>
  )
}

/** What was done today and why, out of the way until it is asked for. */
export function WhatHappened({ desk }: { desk: Desk }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button
        type="button"
        aria-expanded={open}
        className={cn(
          'hover:bg-raised flex min-h-11 w-full items-center gap-2 border-b text-left text-sm font-medium',
          RULE_LINE,
          INSET
        )}
        onClick={() => setOpen(!open)}
      >
        <ChevronRight aria-hidden className={cn('size-4 shrink-0', open && 'rotate-90')} />
        What happened
        <span className="text-text-2 font-normal">{desk.events.length} today</span>
      </button>
      {open ? (
        <>
          {desk.events.length > 0 ? <DeskEvents events={desk.events} /> : null}
          <MorningReview />
        </>
      ) : null}
    </>
  )
}
