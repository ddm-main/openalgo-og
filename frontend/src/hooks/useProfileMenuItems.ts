import { useEffect } from 'react'
import { profileMenuItems } from '@/config/navigation'
import { useBrokerStore } from '@/stores/brokerStore'

export function useProfileMenuItems() {
  const { isLoaded, fetchCapabilities } = useBrokerStore()

  // Standalone layouts can mount without the main app shell having fetched
  // capabilities yet — fetch on demand so gating never runs on stale null.
  useEffect(() => {
    if (!isLoaded) {
      fetchCapabilities()
    }
  }, [isLoaded, fetchCapabilities])

  return profileMenuItems
}
