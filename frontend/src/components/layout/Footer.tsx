import { useAppVersion } from '@/hooks/useAppVersion'
import { cn } from '@/lib/utils'
import { useSessionStore } from '@/stores/sessionStore'

export function Footer({ className }: { className?: string }) {
  const version = useAppVersion()
  const sessions = useSessionStore((s) => s.activeSessionCount)
  return (
    <footer
      className={cn('flex flex-wrap justify-center gap-4 p-3 text-xs text-text-3', className)}
    >
      <span>Copyright 2026</span>
      {version && <span>{version}</span>}
      {sessions > 0 && (
        <span>
          {sessions} {sessions === 1 ? 'session' : 'sessions'}
        </span>
      )}
    </footer>
  )
}
