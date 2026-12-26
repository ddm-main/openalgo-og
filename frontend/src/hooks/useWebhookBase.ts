import { useEffect, useState } from 'react'

/** The address outside services send alerts to: the public one when set, else this page's own. */
export function useWebhookBase(): string {
  const [base, setBase] = useState(window.location.origin)

  // react-doctor-disable-next-line react-doctor/no-fetch-in-effect -- runs once on mount with no inputs, and a failure keeps the page's own address
  useEffect(() => {
    let mounted = true
    fetch('/api/config/host', { credentials: 'include' })
      .then((response) => (response.ok ? response.json() : null))
      .then((data) => {
        // Without a public address the page's own origin stays, as it is the one in use.
        if (mounted && data?.webhook_server && data.is_localhost === false) {
          setBase(data.webhook_server)
        }
      })
      .catch(() => {})
    return () => {
      mounted = false
    }
  }, [])

  return base
}
