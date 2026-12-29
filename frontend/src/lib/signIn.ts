import { fetchCSRFToken } from '@/api/client'
import { readJsonReply } from '@/lib/jsonReply'

const NAME_KEY = 'openalgo-username'

/** The name the trader asked this browser to fill in, or an empty one. */
export function rememberedUsername(): string {
  return localStorage.getItem(NAME_KEY) ?? ''
}

export function rememberUsername(username: string): void {
  if (username) localStorage.setItem(NAME_KEY, username)
  else localStorage.removeItem(NAME_KEY)
}

/** Sign in a browser that was told to stay signed in. Null when the password is needed. */
export async function signInRemembered(): Promise<{ broker: string; redirect: string } | null> {
  const response = await fetch('/auth/login/remembered', {
    method: 'POST',
    credentials: 'include',
    headers: { 'X-CSRFToken': await fetchCSRFToken() },
  })
  const reply = await readJsonReply(response)
  if (reply.status !== 'success') return null
  return {
    broker: typeof reply.broker === 'string' ? reply.broker : '',
    redirect: typeof reply.redirect === 'string' ? reply.redirect : '/broker',
  }
}

/** The brokers with saved sign-in details, and the one used last when only its code is needed. */
export async function savedSignIns(): Promise<{ brokers: string[]; last: string | null }> {
  const reply = await readJsonReply(await fetch('/auth/broker/saved', { credentials: 'include' }))
  if (reply.status !== 'success' || !Array.isArray(reply.brokers))
    return { brokers: [], last: null }
  return {
    brokers: reply.brokers.map(String),
    last: typeof reply.last === 'string' ? reply.last : null,
  }
}

/** Remove a broker's saved details. Returns the reason when they were not removed. */
export async function forgetSignIn(broker: string): Promise<string | null> {
  const failed = 'The saved details were not removed. Try again.'
  try {
    const response = await fetch('/auth/broker/saved/forget', {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': await fetchCSRFToken() },
      body: JSON.stringify({ broker }),
    })
    const reply = await readJsonReply(response)
    return reply.status === 'success' ? null : String(reply.message ?? failed)
  } catch {
    return failed
  }
}
