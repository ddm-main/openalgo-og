import { useMutation, useQueryClient } from '@tanstack/react-query'
import { DAYS_KEY, STOCK_TRADING_KEY, stockTradingApi } from '@/api/stock-trading'
import { wordsOf } from '@/lib/errorWords'
import { showToast } from '@/utils/toast'

/** The two jobs a trader starts. Both only start the work, so the page keeps looking until it is done. */
export function useStockJobs() {
  const queryClient = useQueryClient()
  const refresh = async () => {
    await queryClient.invalidateQueries({ queryKey: STOCK_TRADING_KEY })
    await queryClient.invalidateQueries({ queryKey: DAYS_KEY })
  }
  const load = useMutation({
    mutationFn: stockTradingApi.loadNse,
    onSuccess: refresh,
    onError: (error) => showToast.error(wordsOf(error, 'Loading could not start. Try again.')),
  })
  const scan = useMutation({
    mutationFn: stockTradingApi.scan,
    onSuccess: refresh,
    onError: (error) => showToast.error(wordsOf(error, 'The scan could not start. Try again.')),
  })
  return { load, scan }
}
