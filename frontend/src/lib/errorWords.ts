/** The server's own sentence for a failure, or the page's when there is none. */
export const wordsOf = (error: unknown, fallback: string): string =>
  error instanceof Error && error.message ? error.message : fallback
