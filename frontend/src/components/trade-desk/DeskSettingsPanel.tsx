import { useQuery } from '@tanstack/react-query'
import { SlidersHorizontal } from 'lucide-react'
import { deskKey, tradeDeskApi } from '@/api/trade-desk'
import type { SetupKind } from '@/api/trade-setups'
import { BAND_BUTTON } from '@/components/books-a/bookStyles'
import { Loading, Problem } from '@/components/stock-trading/Section'
import { SidePanel } from '@/components/stock-trading/SidePanel'
import { Button } from '@/components/ui/button'
import { wordsOf } from '@/lib/errorWords'
import { DeskSettingsForm } from './DeskSettings'

const OPTION: SetupKind[] = ['option']

/** The money and the limits of every strategy, from a button on the option pages. */
export function DeskSettingsPanel() {
  const { data, error } = useQuery({
    queryKey: deskKey(OPTION),
    queryFn: () => tradeDeskApi.desk(OPTION),
  })
  return (
    <SidePanel
      title="Settings"
      detail="These hold for every running strategy, stocks and options."
      trigger={
        <Button variant="outline" className={BAND_BUTTON}>
          <SlidersHorizontal aria-hidden />
          <span className="max-sm:sr-only">Settings</span>
        </Button>
      }
    >
      {data ? (
        <DeskSettingsForm key={JSON.stringify(data.settings)} saved={data.settings} />
      ) : error ? (
        <Problem>{wordsOf(error, 'The settings could not be loaded. Reload the page.')}</Problem>
      ) : (
        <Loading>Loading the settings</Loading>
      )}
    </SidePanel>
  )
}
