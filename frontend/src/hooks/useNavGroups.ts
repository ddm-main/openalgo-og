import { type NavGroup, navGroups, profileMenuItems } from '@/config/navigation'
import { useProfileMenuItems } from '@/hooks/useProfileMenuItems'

const PROFILE_HREFS = new Set(profileMenuItems.map((item) => item.href))

export function useNavGroups(): NavGroup[] {
  const shown = new Set(useProfileMenuItems().map((item) => item.href))
  return navGroups
    .map((group) => ({
      ...group,
      items: group.items.filter((item) => !PROFILE_HREFS.has(item.href) || shown.has(item.href)),
    }))
    .filter((group) => group.items.length > 0)
}
