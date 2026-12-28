import { ArrowDown, ArrowUp } from 'lucide-react'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { Button } from '@/components/ui/button'
import { NativeSelect } from '@/components/ui/native-select'
import { cn } from '@/lib/utils'
import { SORTS, type StockSort, startOf } from './stockSort'

/** Chooses the order of a stock list. A second button turns it round. */
export function SortMenu({
  sort,
  without,
  onChange,
}: {
  sort: StockSort | null
  /** A choice this list has no values for. */
  without: 'trend' | 'joined_at'
  onChange: (sort: StockSort | null) => void
}) {
  const Arrow = sort?.down ? ArrowDown : ArrowUp
  return (
    <div className="flex items-center gap-2">
      <NativeSelect
        aria-label="Sort by"
        className="h-11 w-auto md:h-9 xl:h-8"
        value={sort?.key ?? ''}
        onChange={(event) => {
          const chosen = SORTS.find(({ key }) => key === event.target.value)
          onChange(chosen ? startOf(chosen.key) : null)
        }}
      >
        <option value="">Sort by</option>
        {SORTS.filter(({ key }) => key !== without).map(({ key, label }) => (
          <option key={key} value={key}>
            {label}
          </option>
        ))}
      </NativeSelect>
      {sort ? (
        <Button
          variant="outline"
          className={cn(BAND_BUTTON, 'px-2')}
          aria-label="Turn the order round"
          title="Turn the order round"
          onClick={() => onChange({ ...sort, down: !sort.down })}
        >
          <Arrow aria-hidden />
        </Button>
      ) : null}
    </div>
  )
}
