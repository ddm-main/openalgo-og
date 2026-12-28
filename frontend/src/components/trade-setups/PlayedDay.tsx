import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { type ReactNode, useState } from 'react'
import { type PastTest, TESTS_KEY, tradeSetupsApi } from '@/api/trade-setups'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { DayPlayer } from '@/components/day-replay/DayPlayer'
import { shortDayText } from '@/components/stock-trading/dates'
import { Loading, Problem, Section } from '@/components/stock-trading/Section'
import { Button } from '@/components/ui/button'
import { Segmented } from '@/components/ui/segmented'
import { INSET, RULE_LINE } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { showToast } from '@/utils/toast'
import { PriceChecks } from './PriceChecks'
import { resultsOf, SetupComparison } from './TestResults'

/** One replay. `children` choose which, at the start of its band. */
export function PlayedDay({ test, children }: { test: PastTest; children: ReactNode }) {
  const queryClient = useQueryClient()
  const [shown, setShown] = useState<number | null>(null)
  const [day, setDay] = useState<string | null>(null)
  const query = useQuery({
    queryKey: [...TESTS_KEY, test.id],
    queryFn: () => tradeSetupsApi.test(test.id),
    staleTime: Number.POSITIVE_INFINITY,
  })
  const remove = useMutation({
    mutationFn: () => tradeSetupsApi.removeTest(test.id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: TESTS_KEY }),
    onError: (error) =>
      showToast.error(wordsOf(error, 'The replay could not be deleted. Try again.')),
  })
  const result = query.data?.result
  const results = result ? resultsOf(result) : []
  // Several strategies are played together first, because that is how they would run.
  const at = shown ?? results.length - 1
  const setup = results[at]
  const days = setup?.replay?.map((told) => told.date) ?? []
  const chosen = day !== null && days.includes(day) ? day : days[0]
  const byDay = test.request.kind === 'swing'
  return (
    <>
      <div className={cn('flex flex-wrap items-center gap-3 border-b py-3', RULE_LINE, INSET)}>
        {children}
        {setup && results.length > 1 ? (
          <Segmented
            aria-label="Strategy to play"
            className="inline-flex max-w-full overflow-x-auto"
            value={String(at)}
            options={results.map((item, index) => ({ value: String(index), label: item.name }))}
            onValueChange={(value) => setShown(Number(value))}
          />
        ) : null}
        {setup && chosen && !byDay && days.length > 1 ? (
          <Segmented
            aria-label="Day to play"
            className="inline-flex max-w-full overflow-x-auto"
            value={chosen}
            options={days.map((date) => ({ value: date, label: shortDayText(date) }))}
            onValueChange={setDay}
          />
        ) : null}
        <Button
          variant="outline"
          className={cn(BAND_BUTTON, 'ml-auto')}
          disabled={remove.isPending}
          onClick={() => remove.mutate()}
        >
          Delete replay
        </Button>
      </div>
      {test.problem ? <Problem>{test.problem}</Problem> : null}
      {query.isError ? (
        <Problem>
          {wordsOf(query.error, 'The replay could not be loaded. Reload the page.')}
        </Problem>
      ) : null}
      {query.isPending ? <Loading>Loading the replay</Loading> : null}
      {result?.account && setup && chosen ? (
        <DayPlayer
          // Another day or strategy starts at the opening again.
          key={`${test.id}-${at}-${chosen}`}
          testId={test.id}
          line={{ days: byDay ? days : [chosen], byDay }}
          result={setup}
          limits={result.account}
        />
      ) : null}
      {result ? (
        <>
          <Section title="How it ended" detail="Every day of this replay, to its close.">
            <SetupComparison results={results} />
          </Section>
          <PriceChecks result={result} kind={test.request.kind} />
        </>
      ) : null}
    </>
  )
}
