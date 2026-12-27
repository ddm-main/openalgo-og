import { useMutation, useQueryClient } from '@tanstack/react-query'
import { DESK_KEY } from '@/api/trade-desk'
import { wordsOf } from '@/lib/errorWords'
import { showToast } from '@/utils/toast'

/** Something asked of the desk: it reads the desk again, and says why when refused. */
export function useDeskAction<T = void>(
  mutationFn: (input: T) => Promise<unknown>,
  { said, fallback, onDone }: { said?: string; fallback: string; onDone?: () => void }
) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn,
    onSuccess: async () => {
      if (said) showToast.success(said)
      await queryClient.invalidateQueries({ queryKey: DESK_KEY })
      onDone?.()
    },
    onError: async (error) => {
      showToast.error(wordsOf(error, fallback))
      // Part of what was asked may have been done, such as the first of several strategies started.
      await queryClient.invalidateQueries({ queryKey: DESK_KEY })
    },
  })
}
