import { DatabaseBackup, Loader2 } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { adminApi } from '@/api/admin'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { cn } from '@/lib/utils'
import type { BackupsResponse } from '@/types/admin'
import {
  AdminBand,
  AdminPage,
  AdminPanel,
  BAND_BUTTON,
  BackToAdmin,
  PanelNote,
  RULE,
} from './AdminParts'

const LOAD_FAILED = 'The backups could not be read. Check that OpenAlgo is running, then reload.'
const START_FAILED = 'The backup could not be started. Try again.'
const POLL_MS = 1500

const KINDS: Record<BackupsResponse['backups'][number]['kind'], string> = {
  auto: 'Daily',
  manual: 'Made by you',
  'before-restore': 'Before a restore',
}

function sentenceOf(error: unknown, fallback: string): string {
  const message = (error as { response?: { data?: { message?: unknown } } })?.response?.data
    ?.message
  return typeof message === 'string' && message ? message : fallback
}

function madeAt(iso: string): string {
  return new Date(iso).toLocaleString('en-IN', {
    timeZone: 'Asia/Kolkata',
    dateStyle: 'medium',
    timeStyle: 'short',
  })
}

/** Admin, Backups: what has been backed up, and a button to back up now. */
export default function Backups() {
  const [data, setData] = useState<BackupsResponse | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)

  const load = useCallback(async () => {
    try {
      setData(await adminApi.getBackups())
      setProblem(null)
    } catch (error) {
      setProblem(sentenceOf(error, LOAD_FAILED))
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  const running = data?.running ?? false
  useEffect(() => {
    if (!running) return
    const timer = setInterval(load, POLL_MS)
    return () => clearInterval(timer)
  }, [running, load])

  const backUp = async () => {
    setStarting(true)
    try {
      await adminApi.startBackup()
      await load()
    } catch (error) {
      setProblem(sentenceOf(error, START_FAILED))
    } finally {
      setStarting(false)
    }
  }

  const busy = running || starting
  const shown = problem ?? data?.error

  return (
    <AdminPage title="Backups" aria-busy={!data && !problem ? true : undefined}>
      <AdminBand
        back={<BackToAdmin />}
        description="Everything OpenAlgo has saved, copied once a day while it runs and whenever you ask."
        actions={
          <Button className={BAND_BUTTON} onClick={backUp} disabled={!data || busy}>
            {busy ? (
              <Loader2 className="animate-spin motion-reduce:animate-none" aria-hidden="true" />
            ) : (
              <DatabaseBackup aria-hidden="true" />
            )}
            {busy ? 'Backing up' : 'Back up now'}
          </Button>
        }
      />

      {shown ? (
        <div className={cn('border-b border-line p-3 xl:p-4', RULE)}>
          <Alert variant="destructive">
            <AlertDescription>{shown}</AlertDescription>
          </Alert>
        </div>
      ) : null}

      {data ? (
        <AdminPanel
          title={<h2>Your backups</h2>}
          meta={`${data.backups.length}`}
          className={cn('border-b border-line', RULE)}
        >
          <PanelNote>
            Saved in <span className="text-foreground font-mono break-all">{data.folder}</span>. The
            newest {data.keep_automatic} daily backups are kept, and the ones you make are never
            deleted. Each file holds your broker keys, so keep it private. To restore one, stop
            OpenAlgo and run{' '}
            <code className="text-foreground font-mono">
              uv run python scripts/backup.py restore
            </code>{' '}
            with the file's path.
          </PanelNote>
          {data.backups.length === 0 ? (
            <p className="text-text-2 px-(--card-pad) py-6 text-sm">
              No backup yet. The first daily one is made a few minutes after OpenAlgo starts.
            </p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Made</TableHead>
                  <TableHead>Kind</TableHead>
                  <TableHead className="text-right">Size</TableHead>
                  <TableHead className="max-md:hidden">File</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.backups.map((backup) => (
                  <TableRow key={backup.name}>
                    <TableCell>{madeAt(backup.made_at)}</TableCell>
                    <TableCell>{KINDS[backup.kind]}</TableCell>
                    <TableCell className="text-right font-mono">
                      {(backup.size / 1e6).toFixed(1)} MB
                    </TableCell>
                    <TableCell className="font-mono text-xs max-md:hidden">{backup.name}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </AdminPanel>
      ) : null}
    </AdminPage>
  )
}
