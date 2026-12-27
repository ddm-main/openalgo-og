import { useMutation, useQueryClient } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import {
  type ComparedRule,
  type SetupKind,
  setupsKey,
  type TestResult,
  tradeSetupsApi,
} from '@/api/trade-setups'
import { BOOK_TABLE, signTone } from '@/components/books-a/bookStyles'
import { Section } from '@/components/stock-trading/Section'
import { rupees } from '@/components/trade-desk/format'
import { Button } from '@/components/ui/button'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { INSET, MISSING } from '@/lib/classes'
import { wordsOf } from '@/lib/errorWords'
import { cn } from '@/lib/utils'
import { showToast } from '@/utils/toast'

/** The longest name a strategy can have. */
const NAME_LENGTH = 60

const DOUBTS: Record<string, string> = {
  few: 'fewer than 30 trades',
  loses: 'made no money after charges',
  latest_loses: 'made no money in the latest days',
  lucky: 'its two best trades made all of its profit',
}

const money = (value: number): ReactNode => (
  <span className={signTone(value)}>{rupees.format(value)}</span>
)

function verdictOf(rule: ComparedRule): string {
  if (rule.doubts.length === 0) return 'Worth trying in Sandbox'
  if (rule.all.trades === 0) return 'Leave out: it never traded'
  return `Leave out: ${rule.doubts.map((doubt) => DOUBTS[doubt] ?? doubt).join(', ')}`
}

function detailOf(rules: ComparedRule[]): string {
  const kept = rules.filter((rule) => rule.doubts.length === 0).length
  const found =
    kept === 0
      ? 'No entry rule passed every check, so do not trade this strategy yet. Change its exits or its stocks and compare again.'
      : `${kept} of ${rules.length} entry rules passed every check.`
  return `${found} Each rule traded the same days alone, with everything else in the strategy unchanged. The more rules you try, the more likely one looks good by luck, so run it in Sandbox before Live.`
}

/** One strategy with every entry rule, the ones worth trying first. */
export function RuleComparison({
  compared,
  kind,
  setupName,
}: {
  compared: NonNullable<TestResult['compared']>
  kind: SetupKind
  setupName: string
}) {
  const queryClient = useQueryClient()
  const save = useMutation({
    mutationFn: (rule: ComparedRule) =>
      tradeSetupsApi.add(
        kind,
        `${rule.name}, from ${setupName}`.slice(0, NAME_LENGTH).trim(),
        rule.config
      ),
    onSuccess: async () => {
      showToast.success('Saved as a strategy.')
      await queryClient.invalidateQueries({ queryKey: setupsKey(kind) })
    },
    onError: (error) =>
      showToast.error(wordsOf(error, 'The strategy could not be saved. Try again in a minute.')),
  })
  return (
    <Section title="Every entry rule" detail={detailOf(compared.rules)}>
      <Table className={BOOK_TABLE} aria-label="Every entry rule">
        <TableHeader>
          <TableRow>
            <TableHead>Entry rule</TableHead>
            <TableHead>Result</TableHead>
            <TableHead className="text-right">Profit after charges</TableHead>
            <TableHead className="text-right">Earlier days</TableHead>
            <TableHead className="text-right">Latest days</TableHead>
            <TableHead className="text-right">Without best two</TableHead>
            <TableHead className="text-right">Trades</TableHead>
            <TableHead className="text-right">Won</TableHead>
            <TableHead className="text-right">Largest fall</TableHead>
            <TableHead>
              <span className="sr-only">Save</span>
            </TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {compared.rules.map((rule) => (
            <TableRow key={rule.rule}>
              <TableCell className="font-medium">
                {rule.name}
                {rule.own ? (
                  <span className="text-text-2 block text-xs font-normal">Your strategy now</span>
                ) : null}
              </TableCell>
              <TableCell className="min-w-52 whitespace-normal">{verdictOf(rule)}</TableCell>
              <TableCell className="text-right font-mono">{money(rule.all.net)}</TableCell>
              <TableCell className="text-right font-mono">
                {rule.earlier ? money(rule.earlier.net) : MISSING}
              </TableCell>
              <TableCell className="text-right font-mono">
                {rule.latest ? money(rule.latest.net) : MISSING}
              </TableCell>
              <TableCell className="text-right font-mono">{money(rule.without_best)}</TableCell>
              <TableCell className="text-right font-mono">{rule.all.trades}</TableCell>
              <TableCell className="text-right font-mono">
                {rule.all.win_rate === null ? MISSING : `${rule.all.win_rate}%`}
              </TableCell>
              <TableCell className="text-right font-mono">
                {rupees.format(rule.all.largest_fall)}
              </TableCell>
              <TableCell>
                {rule.own ? null : (
                  <Button
                    variant="outline"
                    size="sm"
                    aria-label={`Save ${rule.name} as a strategy`}
                    disabled={save.isPending}
                    onClick={() => save.mutate(rule)}
                  >
                    Save
                  </Button>
                )}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {compared.untried.length > 0 ? (
        <ul className={cn('text-text-2 flex flex-col gap-1 py-3 text-sm', INSET)}>
          {compared.untried.map((rule) => (
            <li key={rule.name}>
              {rule.name} was not tried. {rule.problem}
            </li>
          ))}
        </ul>
      ) : null}
    </Section>
  )
}
