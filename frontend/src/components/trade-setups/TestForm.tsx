import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router'
import {
  type PastTest,
  type SavedSetup,
  type SetupKind,
  TESTS_KEY,
  type TestList,
  tradeSetupsApi,
} from '@/api/trade-setups'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { KindSwitch } from '@/components/stock-trading/KindSwitch'
import { Section } from '@/components/stock-trading/Section'
import { SidePanel } from '@/components/stock-trading/SidePanel'
import { FIELD } from '@/components/trade-setups/SettingField'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { NativeSelect } from '@/components/ui/native-select'
import { Progress } from '@/components/ui/progress'
import { Segmented } from '@/components/ui/segmented'
import { INSET, MICRO } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { showToast } from '@/utils/toast'

const TEST_DETAIL =
  'Trades past days on real prices with your charges and limits. The first test downloads prices, about a second a stock.'
const REPLAY_DETAIL =
  'Plays a past day back on real prices, with practice money. The first replay downloads prices, about a second a stock.'
const OPTION_DETAIL =
  'Buys the option your strategy would have chosen, minute by minute. Days before the last expiry need prices OpenAlgo saved in the evenings.'
const TODAY_DETAIL =
  'A test looks back at past days. To trade today, run the strategy: Sandbox uses practice money at live prices, Live uses real money.'
const COMPARE_DETAIL =
  'Tries one strategy with each entry rule in turn, and keeps the last third of the days apart to check the winners on.'

type Span = 'last' | 'five' | 'chosen'

const numberFrom = (text: string): number => (text.trim() === '' ? Number.NaN : Number(text))

/** Asks for a past test, or with `replay` for a day to be played back. */
export function NewTest({
  kind,
  setups,
  limits,
  running,
  replay = false,
  only = null,
  onKind,
  onStarted,
  onClose,
}: {
  kind: SetupKind
  setups: SavedSetup[]
  limits: TestList
  running: boolean
  replay?: boolean
  /** The one strategy to start with, in place of all of them. */
  only?: number | null
  onKind?: (kind: SetupKind) => void
  onStarted: (id: number) => void
  onClose: () => void
}) {
  const queryClient = useQueryClient()
  const option = kind === 'option'
  const [chosen, setChosen] = useState<number[]>(() =>
    setups.some((setup) => setup.id === only)
      ? setups.flatMap(({ id }) => (id === only ? [id] : []))
      : setups.slice(0, limits.most_setups).map((setup) => setup.id)
  )
  const [days, setDays] = useState(replay ? '20' : kind === 'swing' ? '250' : option ? '5' : '10')
  const [lastDay, setLastDay] = useState('')
  const [compare, setCompare] = useState(false)
  const [today, setToday] = useState(false)
  const [span, setSpan] = useState<Span>('last')
  const [source, setSource] = useState('own')
  // A swing replay goes on a day at a time, so it takes a number of days.
  const oneDay = replay && kind !== 'swing'
  const mostDays =
    kind !== 'swing'
      ? limits.most_days
      : replay
        ? limits.most_replay_swing_days
        : limits.most_swing_days
  const [symbols, setSymbols] = useState('')
  const [worse, setWorse] = useState(option ? '0.5' : '0.05')

  const [picked, setPicked] = useState<number | null>(null)
  const compared = setups.find((setup) => setup.id === picked)?.id ?? setups[0].id

  const start = useMutation({
    mutationFn: async () => {
      const names = source === 'own' ? [] : symbols.split(/[\s,]+/).filter(Boolean)
      if (oneDay && span === 'chosen' && !lastDay) throw new Error('Choose a day.')
      if (source !== 'own' && names.length === 0) throw new Error('Type at least one stock.')
      return tradeSetupsApi.startTest({
        setup_ids: compare
          ? [compared]
          : chosen.filter((id) => setups.some((setup) => setup.id === id)),
        days: oneDay ? (span === 'five' ? limits.most_replay_days : 1) : numberFrom(days),
        symbols: names,
        worse_pct: numberFrom(worse),
        ...(compare ? { compare } : {}),
        ...(!replay && lastDay ? { last_day: lastDay } : {}),
        ...(replay ? { replay, last_day: oneDay && span === 'chosen' ? lastDay : null } : {}),
      })
    },
    onSuccess: async (id) => {
      onStarted(id)
      onClose()
      await queryClient.invalidateQueries({ queryKey: TESTS_KEY })
    },
    onError: (error) =>
      showToast.error(wordsOf(error, 'The test could not start. Try again in a minute.')),
  })

  const own = chosen.find((id) => setups.some((setup) => setup.id === id))
  const runLink = `${option ? '/option-trading/run' : '/stock-trading/strategies'}?start=${only ?? own ?? setups[0].id}`

  return (
    <SidePanel
      open
      onOpenChange={(open) => !open && onClose()}
      title={replay ? 'New replay' : 'New test'}
      detail={
        today
          ? TODAY_DETAIL
          : option
            ? OPTION_DETAIL
            : replay
              ? REPLAY_DETAIL
              : compare
                ? COMPARE_DETAIL
                : TEST_DETAIL
      }
      footer={
        today ? (
          <Button asChild className={BAND_BUTTON}>
            <Link to={runLink}>Choose Sandbox or Live</Link>
          </Button>
        ) : (
          <Button
            className={BAND_BUTTON}
            disabled={running || start.isPending || (!compare && chosen.length === 0)}
            onClick={() => start.mutate()}
          >
            {replay ? 'Start replay' : 'Start test'}
          </Button>
        )
      }
    >
      <div className={cn('flex flex-col items-start gap-5 py-4', INSET)}>
        {replay ? null : (
          <div className="flex flex-col gap-1">
            <span className={MICRO}>When</span>
            <Segmented
              aria-label="When"
              value={today ? 'today' : 'past'}
              options={[
                { value: 'past', label: 'Past days' },
                { value: 'today', label: 'Today, live prices' },
              ]}
              onValueChange={(value) => setToday(value === 'today')}
            />
          </div>
        )}
        {today ? null : (
          <>
            {onKind ? (
              <div className="flex flex-col gap-1">
                <span className={MICRO}>Kind of strategy</span>
                <KindSwitch kind={kind} onKind={onKind} />
              </div>
            ) : null}
            {replay || option ? null : (
              <div className="flex flex-col gap-1">
                <span className={MICRO}>What to test</span>
                <Segmented
                  aria-label="What to test"
                  value={compare ? 'rules' : 'setups'}
                  options={[
                    { value: 'setups', label: 'My strategies' },
                    { value: 'rules', label: 'Every entry rule' },
                  ]}
                  onValueChange={(value) => {
                    setCompare(value === 'rules')
                    // The last third is kept apart, so a comparison needs every day it can have.
                    if (value === 'rules') setDays(String(mostDays))
                  }}
                />
              </div>
            )}
            {compare ? (
              <label className="flex flex-col gap-1">
                <span className={MICRO}>Strategy</span>
                <NativeSelect
                  className={cn(FIELD, 'w-auto max-w-full')}
                  value={compared}
                  onChange={(event) => setPicked(Number(event.target.value))}
                >
                  {setups.map((setup) => (
                    <option key={setup.id} value={setup.id}>
                      {setup.name}
                    </option>
                  ))}
                </NativeSelect>
              </label>
            ) : (
              <fieldset className="flex flex-col gap-2">
                <legend className={cn(MICRO, 'mb-1')}>
                  Strategies (up to {limits.most_setups})
                </legend>
                {setups.map((setup) => {
                  const on = chosen.includes(setup.id)
                  return (
                    <label key={setup.id} className="flex items-center gap-2 text-sm">
                      <Checkbox
                        checked={on}
                        disabled={!on && chosen.length >= limits.most_setups}
                        onCheckedChange={() =>
                          setChosen(
                            on ? chosen.filter((id) => id !== setup.id) : [...chosen, setup.id]
                          )
                        }
                      />
                      {setup.name}
                    </label>
                  )
                })}
              </fieldset>
            )}
            {oneDay ? (
              <div className="flex flex-col gap-1">
                <span className={MICRO}>Days</span>
                <Segmented
                  aria-label="Days"
                  value={span}
                  options={[
                    { value: 'last', label: 'Last trading day' },
                    { value: 'five', label: `Last ${limits.most_replay_days} trading days` },
                    { value: 'chosen', label: 'A day I choose' },
                  ]}
                  onValueChange={(value) => setSpan(value as Span)}
                />
                {span === 'chosen' ? (
                  <Input
                    aria-label="Day to replay"
                    type="date"
                    className={cn(FIELD, 'mt-1 w-44 font-mono')}
                    value={lastDay}
                    onChange={(event) => setLastDay(event.target.value)}
                  />
                ) : null}
              </div>
            ) : (
              <label className="flex flex-col gap-1">
                <span className={MICRO}>
                  Trading days (
                  {compare ? `${limits.fewest_compared_days} to ${mostDays}` : `up to ${mostDays}`})
                </span>
                <Input
                  type="number"
                  min={compare ? limits.fewest_compared_days : 1}
                  max={mostDays}
                  className={cn(FIELD, 'w-32 font-mono')}
                  value={days}
                  onChange={(event) => setDays(event.target.value)}
                />
              </label>
            )}
            {replay ? null : (
              <label className="flex flex-col gap-1">
                <span className={MICRO}>Last day (empty for the last trading day)</span>
                <Input
                  type="date"
                  className={cn(FIELD, 'w-44 font-mono')}
                  value={lastDay}
                  onChange={(event) => setLastDay(event.target.value)}
                />
              </label>
            )}
            {option ? null : (
              <div className="flex flex-col gap-1">
                <span className={MICRO}>Stocks</span>
                <Segmented
                  aria-label="Stocks"
                  value={source}
                  options={[
                    { value: 'own', label: "Each strategy's own stocks" },
                    { value: 'chosen', label: 'Stocks I choose' },
                  ]}
                  onValueChange={setSource}
                />
                {source === 'chosen' ? (
                  <Input
                    aria-label="Stocks to test"
                    placeholder="RELIANCE, SBIN"
                    className={cn(FIELD, 'mt-1 w-80 max-w-full')}
                    value={symbols}
                    onChange={(event) => setSymbols(event.target.value)}
                  />
                ) : null}
              </div>
            )}
            <label className="flex flex-col gap-1">
              <span className={MICRO}>Worse price on each order (%)</span>
              <Input
                type="number"
                min={0}
                max={5}
                step="any"
                className={cn(FIELD, 'w-32 font-mono')}
                value={worse}
                onChange={(event) => setWorse(event.target.value)}
              />
            </label>
            <p className="text-text-2 text-sm">
              Charges use the brokerage you have saved. If your broker charges less, the result is
              better.{' '}
              <Link to="/sandbox/commissions" className="underline underline-offset-2">
                Change it
              </Link>
            </p>
          </>
        )}
      </div>
    </SidePanel>
  )
}

export function RunningTest({ test, title }: { test: PastTest; title: string }) {
  const queryClient = useQueryClient()
  const stop = useMutation({
    mutationFn: () => tradeSetupsApi.stopTest(test.id),
    onSettled: () => queryClient.invalidateQueries({ queryKey: TESTS_KEY }),
    onError: (error) =>
      showToast.error(wordsOf(error, 'The test could not be stopped. Try again.')),
  })
  const counted =
    test.total > 0
      ? ` ${test.done} of ${test.total}${test.request.kind === 'option' ? '' : ' stocks'}.`
      : ''
  return (
    <Section
      title={title}
      detail={`${test.stage || 'Starting'}.${counted} You can leave this page.`}
      actions={
        <Button
          variant="outline"
          className={BAND_BUTTON}
          disabled={stop.isPending}
          onClick={() => stop.mutate()}
        >
          Stop test
        </Button>
      }
    >
      <div className={cn('py-3', INSET)}>
        <Progress
          aria-label="Test progress"
          tone="accent"
          value={test.total > 0 ? test.done : undefined}
          max={test.total || 100}
        />
      </div>
    </Section>
  )
}
