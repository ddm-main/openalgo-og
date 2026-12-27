import { useSearchParams } from 'react-router'

const DATE = /^\d{4}-\d{2}-\d{2}$/

/** The day a page shows: the one in its address, else today, or the last trading day. */
export function useShownDay(now: {
  today: string
  trading_day: boolean
  last_trading_day: string
}): [string, (day: string | null) => void] {
  const [params, setParams] = useSearchParams()
  const asked = params.get('day') ?? ''
  const usual = now.trading_day ? now.today : now.last_trading_day
  const day = DATE.test(asked) && asked <= now.today ? asked : usual
  return [day, (next) => setParams(next === null ? {} : { day: next }, { replace: true })]
}
