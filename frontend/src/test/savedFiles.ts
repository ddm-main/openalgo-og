import { afterEach, vi } from 'vitest'

export interface SavedFile {
  name: string
  /** The file's lines, without the mark that says it is UTF-8. */
  lines: () => Promise<string[]>
}

const undo: (() => void)[] = []
afterEach(() => {
  for (const each of undo.splice(0)) each()
})

/** Collect what the page downloads for the rest of a test, in place of the browser saving it. */
export function savedFiles(): SavedFile[] {
  const files: SavedFile[] = []
  const blobs = new Map<string, Blob>()
  const { createObjectURL, revokeObjectURL } = URL
  URL.createObjectURL = (blob) => {
    const url = `blob:test/${blobs.size}`
    blobs.set(url, blob as Blob)
    return url
  }
  URL.revokeObjectURL = () => {}
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function saved(
    this: HTMLAnchorElement
  ) {
    const blob = blobs.get(this.href)
    if (!blob) return
    files.push({
      name: this.download,
      lines: async () =>
        (await blob.text())
          .replace(/^\ufeff/, '')
          .trimEnd()
          .split(/\r?\n/),
    })
  })
  undo.push(() => {
    click.mockRestore()
    Object.assign(URL, { createObjectURL, revokeObjectURL })
  })
  return files
}
