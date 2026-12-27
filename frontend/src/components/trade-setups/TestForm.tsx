import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import {
  type PastTest,
  type SavedSetup,
  type SetupKind,
  TESTS_KEY,
  type TestList,
  tradeSetupsApi,
} from '@/api/trade-setups'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { Section } from '@/components/stock-trading/Section'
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
  'Trades each setup on past days with your charges, under the money, trade and loss limits on Run Setups, using only what was known at the time. The first test downloads past prices from your broker, about a second a stock, so it can take many minutes.'
const REPLAY_DETAIL =
  'Starts with no trades and your practice money, then plays it back on real past prices: intraday setups minute by minute, swing setups day by day. The money, trade and loss limits on Run Setups apply. Nothing is ordered. The first replay downloads prices from your broker, so it can take many minutes.'

const OPTION_DETAIL =
  "Takes the signals from the index, buys the option your setup would have chosen that day from NSE's own list, and prices it minute by minute. Your broker drops an option once it expires, so days before the last expiry need prices OpenAlgo saved in the evenings. Nothing is ordered."

const COMPARE_DETAIL =
  'Tries one setup with each entry rule in turn on the same past days, and keeps the last third of the days apart to check the winners on. Rules with too few trades, a loss in the latest days, or a profit from only two trades are marked to leave out.'

type Span = 'last' | 'five' | 'chosen'

const numberFrom = (text: string): number => (text.trim() === '' ? Number.NaN : Number(text))

/** Asks for a past test, or with `replay` for a day to be played back. */
export function NewTest({
  kind,
  setups,
  limits,
  running,
  replay = false,
  onKind,
  onStarted,
}: {
  kind: SetupKind
  setups: SavedSetup[]
  limits: TestList
  running: boolean
  replay?: boolean
  onKind?: (kind: SetupKind) => void
  onStarted: (id: number) => void
}) {
  const queryClient = useQueryClient()
  const option = kind === 'option'
  const [chosen, setChosen] = useState<number[]>(() =>
    setups.slice(0, limits.most_setups).map((setup) => setup.id)
  )
  const [days, setDays] = useState(replay ? '20' : kind === 'swing' ? '250' : option ? '5' : '10')
  const [lastDay, setLastDay] = useState('')
  const [compare, setCompare] = useState(false)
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
        ...(replay ? { replay, last_day: oneDay && span === 'chosen' ? lastDay : null } : {}),
      })
    },
    onSuccess: async (id) => {
      onStarted(id)
      await queryClient.invalidateQueries({ queryKey: TESTS_KEY })
    },
    onError: (error) =>
      showToast.error(wordsOf(error, 'The test could not start. Try again in a minute.')),
  })

  return (
    <Section
      title={replay ? 'New replay' : 'New test'}
      detail={
        option ? OPTION_DETAIL : replay ? REPLAY_DETAIL : compare ? COMPARE_DETAIL : TEST_DETAIL
      }
      actions={
        <Button
          className={BAND_BUTTON}
          disabled={running || start.isPending || (!compare && chosen.length === 0)}
          onClick={() => start.mutate()}
        >
          {replay ? 'Start replay' : 'Start test'}
        </Button>
      }
    >
      <div className={cn('flex flex-wrap items-start gap-x-8 gap-y-4 py-3', INSET)}>
        {onKind ? (
          <div className="flex flex-col gap-1">
            <span className={MICRO}>Kind of setup</span>
            <Segmented
              aria-label="Kind of setup"
              value={kind}
              options={[
                { value: 'stock', label: 'Intraday' },
                { value: 'swing', label: 'Swing' },
              ]}
              onValueChange={(value) => onKind(value === 'swing' ? 'swing' : 'stock')}
            />
          </div>
        ) : null}
        {replay || option ? null : (
          <div className="flex flex-col gap-1">
            <span className={MICRO}>What to test</span>
            <Segmented
              aria-label="What to test"
              value={compare ? 'rules' : 'setups'}
              options={[
                { value: 'setups', label: 'My setups' },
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
            <span className={MICRO}>Setup</span>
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
            <legend className={cn(MICRO, 'mb-1')}>Setups (up to {limits.most_setups})</legend>
            {setups.map((setup) => {
              const on = chosen.includes(setup.id)
              return (
                <label key={setup.id} className="flex items-center gap-2 text-sm">
                  <Checkbox
                    checked={on}
                    disabled={!on && chosen.length >= limits.most_setups}
                    onCheckedChange={() =>
                      setChosen(on ? chosen.filter((id) => id !== setup.id) : [...chosen, setup.id])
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
        {option ? null : (
          <div className="flex flex-col gap-1">
            <span className={MICRO}>Stocks</span>
            <Segmented
              aria-label="Stocks"
              value={source}
              options={[
                { value: 'own', label: "Each setup's own stocks" },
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
      </div>
    </Section>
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
