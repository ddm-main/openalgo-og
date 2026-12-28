import { isAxiosError } from 'axios'

/** The server's own sentence for a failure, or the page's when there is none. */
export const wordsOf = (error: unknown, fallback: string): string =>
  error instanceof Error && error.message ? error.message : fallback

/** The setting a refusal is about, such as `exits.stop.value`, or null when it names none. */
export function fieldOf(error: unknown): string | null {
  if (!isAxiosError(error)) return null
  const field: unknown = error.response?.data?.field
  return typeof field === 'string' ? field : null
}
