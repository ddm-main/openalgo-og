import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useRef } from 'react'
import { type StockTradingState, stockTradingApi } from '@/api/stock-trading'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { Button } from '@/components/ui/button'
import { wordsOf } from '@/lib/errorWords'
import { showToast } from '@/utils/toast'
import { Section } from './Section'

/** The server refuses a longer file; one far over it is not worth reading here. */
const MOST_BYTES = 6_000_000

const date = new Intl.DateTimeFormat('en-IN', {
  day: 'numeric',
  month: 'short',
  year: 'numeric',
  timeZone: 'Asia/Kolkata',
})

/** Upload a CSV of company figures, such as P/E, that no price feed carries. */
export function CompanyFigures({ file }: { file: StockTradingState['company_file'] }) {
  const queryClient = useQueryClient()
  const picker = useRef<HTMLInputElement>(null)
  const upload = useMutation({
    mutationFn: async (chosen: File) => {
      if (chosen.size > MOST_BYTES) throw new Error('The file is too large. Export fewer columns.')
      return stockTradingApi.uploadCompanyFigures(await chosen.text())
    },
    onSuccess: async ({ companies, with_pe }) => {
      showToast.success(`${companies} companies saved, ${with_pe} with a P/E.`)
      // The day's state and every open stock detail.
      await queryClient.invalidateQueries({ queryKey: ['stock-trading'] })
    },
    onError: (error) =>
      showToast.error(wordsOf(error, 'The file could not be uploaded. Try again.')),
  })
  return (
    <Section
      title="Company figures"
      detail={
        file
          ? `${file.companies} companies, uploaded ${date.format(new Date(file.uploaded_at))}. A new file replaces it.`
          : 'NSE and brokers send no P/E. Upload a CSV from your screener with a column called NSE Code or Symbol, and one called P/E, for the P/E filter and the stock details.'
      }
      actions={
        <>
          <input
            ref={picker}
            type="file"
            accept=".csv,text/csv"
            aria-label="Company figures file"
            className="sr-only"
            tabIndex={-1}
            onChange={(event) => {
              const chosen = event.target.files?.[0]
              // Cleared, so choosing the same file again still counts as a choice.
              event.target.value = ''
              if (chosen) upload.mutate(chosen)
            }}
          />
          <Button
            variant="outline"
            className={BAND_BUTTON}
            disabled={upload.isPending}
            onClick={() => picker.current?.click()}
          >
            {file ? 'Replace file' : 'Upload file'}
          </Button>
        </>
      }
    />
  )
}
