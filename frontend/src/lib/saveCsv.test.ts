import { afterEach, expect, it, vi } from 'vitest'
import { downloadBlob } from '@/lib/agent/cardImage'
import { saveCsv } from './saveCsv'

vi.mock('@/lib/agent/cardImage', () => ({ downloadBlob: vi.fn() }))

afterEach(() => vi.clearAllMocks())

/** The bytes as they are saved: reading a file as text drops its first mark. */
const bytesOf = (file: Blob) =>
  new Promise<Uint8Array>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(new Uint8Array(reader.result as ArrayBuffer))
    reader.onerror = () => reject(reader.error)
    reader.readAsArrayBuffer(file)
  })

it('marks the file as UTF-8, so Excel shows ₹ and names right', async () => {
  saveCsv('trades', ['Profit'], [['₹5']])
  const [file, name] = vi.mocked(downloadBlob).mock.calls[0]
  expect(name).toBe('trades.csv')
  const bytes = await bytesOf(file)
  expect([...bytes.slice(0, 3)]).toEqual([0xef, 0xbb, 0xbf])
  expect(new TextDecoder().decode(bytes).split(/\r?\n/).slice(0, 2)).toEqual(['Profit', '₹5'])
})

it('leaves an unknown figure empty, never a zero', async () => {
  saveCsv('trades', ['A', 'B', 'C'], [[null, undefined, 0]])
  const bytes = await bytesOf(vi.mocked(downloadBlob).mock.calls[0][0])
  expect(new TextDecoder().decode(bytes).split(/\r?\n/)[1]).toBe(',,0')
})
