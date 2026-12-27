import { Download } from 'lucide-react'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { Button } from '@/components/ui/button'

/** Saves a table of the page as a file for Excel. */
export function DownloadButton({ what, onSave }: { what: string; onSave: () => void }) {
  return (
    <Button
      variant="outline"
      className={BAND_BUTTON}
      aria-label={`Download ${what} for Excel`}
      onClick={onSave}
    >
      <Download aria-hidden />
      Excel
    </Button>
  )
}
