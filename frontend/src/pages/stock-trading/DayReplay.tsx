import { useQuery } from '@tanstack/react-query'
import { Plus, Rewind } from 'lucide-react'
import { useState } from 'react'
import { type PastTest, setupsKey, TESTS_KEY, tradeSetupsApi } from '@/api/trade-setups'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { shortDayText } from '@/components/stock-trading/dates'
import { Loading, Problem } from '@/components/stock-trading/Section'
import { PlayedDay } from '@/components/trade-setups/PlayedDay'
import { FIELD } from '@/components/trade-setups/SettingField'
import { NewTest, RunningTest } from '@/components/trade-setups/TestForm'
import { Button } from '@/components/ui/button'
import { EmptyState } from '@/components/ui/empty-state'
import { NativeSelect } from '@/components/ui/native-select'
import { PageHeader } from '@/components/ui/page-header'
import { INSET, RULE_LINE } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'

const TITLE = 'Day replay'
const RUNNING_MS = 3_000

const when = new Intl.DateTimeFormat('en-IN', {
  day: 'numeric',
  month: 'short',
  hour: 'numeric',
  minute: '2-digit',
  timeZone: 'Asia/Kolkata',
})
const ENDED: Partial<Record<PastTest['status'], string>> = {
  failed: ' (did not finish)',
  stopped: ' (stopped)',
}

function nameOf(test: PastTest): string {
  const names = test.request.setups.map((setup) => setup.name).join(', ')
  const { summary } = test
  const days = !summary
    ? when.format(new Date(test.started_at))
    : summary.from === summary.to
      ? shortDayText(summary.from)
      : `${shortDayText(summary.from)} to ${shortDayText(summary.to)}`
  return `${days}: ${names}${ENDED[test.status] ?? ''}`
}

/** Plays past days of option strategies back. Stock days are played from their test. */
export default function DayReplay() {
  const [chosenId, setChosenId] = useState<number | null>(null)
  const [adding, setAdding] = useState(false)
  const setups = useQuery({
    queryKey: setupsKey('option'),
    queryFn: () => tradeSetupsApi.setups('option'),
  })
  const tests = useQuery({
    queryKey: TESTS_KEY,
    queryFn: tradeSetupsApi.tests,
    refetchInterval: ({ state }) =>
      state.data?.tests.some((test) => test.status === 'running') ? RUNNING_MS : false,
  })
  const error = setups.error ?? tests.error
  if (!setups.data || !tests.data) {
    return (
      <div data-page-flush>
        <PageHeader title={TITLE} />
        {error ? (
          <Problem>{wordsOf(error, 'Replays could not be loaded. Reload the page.')}</Problem>
        ) : (
          <Loading>Loading your replays</Loading>
        )}
      </div>
    )
  }
  const running = tests.data.tests.find((test) => test.status === 'running')
  const ended = tests.data.tests.filter(
    ({ request, status }) => request.kind === 'option' && request.replay && status !== 'running'
  )
  const chosen = ended.find((test) => test.id === chosenId)
  const picker = (
    <NativeSelect
      aria-label="Replay to look at"
      className={cn(FIELD, 'w-auto max-w-full')}
      value={chosen?.id ?? ''}
      onChange={(event) => setChosenId(Number(event.target.value))}
    >
      {chosen ? null : <option value="">Choose an earlier replay</option>}
      {ended.map((test) => (
        <option key={test.id} value={test.id}>
          {nameOf(test)}
        </option>
      ))}
    </NativeSelect>
  )
  return (
    <div data-page-flush className="flex min-w-0 flex-col">
      <PageHeader
        title={TITLE}
        actions={
          <Button className={BAND_BUTTON} onClick={() => setAdding(true)}>
            <Plus aria-hidden />
            New replay
          </Button>
        }
      />
      {adding ? (
        <NewTest
          replay
          strategies={setups.data.setups.map((setup) => ({ kind: 'option', setup }))}
          limits={tests.data}
          running={running !== undefined}
          onStarted={setChosenId}
          onClose={() => setAdding(false)}
        />
      ) : null}
      {running ? (
        <RunningTest
          test={running}
          title={running.request.replay ? 'Getting the replay ready' : 'A past test is running'}
        />
      ) : null}
      {chosen ? (
        <PlayedDay key={chosen.id} test={chosen}>
          {picker}
        </PlayedDay>
      ) : ended.length > 0 ? (
        <div className={cn('border-b py-3', RULE_LINE, INSET)}>{picker}</div>
      ) : running ? null : (
        <EmptyState
          icon={Rewind}
          title="No replays yet"
          description="Play a past day back as if it were live, on real prices, and watch each trade open and close."
        />
      )}
    </div>
  )
}
