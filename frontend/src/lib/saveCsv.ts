import { tableCsv } from '@/lib/agent/answerTable'
import { downloadBlob } from '@/lib/agent/cardImage'

export type CsvCell = string | number | null | undefined

const text = (cell: CsvCell): string => (cell === null || cell === undefined ? '' : String(cell))

/**
 * Download a table as a file Excel opens, marked as UTF-8 so ₹ and names read
 * right, with any cell a spreadsheet would run as a formula made plain text.
 */
export function saveCsv(name: string, headers: string[], rows: CsvCell[][]): void {
  const table = { headers, rows: rows.map((row) => row.map(text)) }
  const file = new Blob([`\ufeff${tableCsv(table)}`], { type: 'text/csv;charset=utf-8' })
  downloadBlob(file, `${name}.csv`)
}
