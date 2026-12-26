import { Check, CircleAlert } from 'lucide-react'
import { useState } from 'react'
import { useNavigate } from 'react-router'
import { fetchCSRFToken } from '@/api/client'
import { CentredSignInFrame } from '@/components/sign-in/SignInFrame'
import {
  ACTION,
  CAPTION,
  FIELD,
  FIELD_STACK,
  FORM_STACK,
  PANEL_TITLE,
  RULE,
} from '@/components/sign-in/signInStyles'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Spinner } from '@/components/ui/page-loader'
import { cn } from '@/lib/utils'
import { showToast } from '@/utils/toast'

interface PasswordRequirements {
  length: boolean
  uppercase: boolean
  lowercase: boolean
  number: boolean
  special: boolean
}

function checkPasswordRequirements(password: string): PasswordRequirements {
  return {
    length: password.length >= 8,
    uppercase: /[A-Z]/.test(password),
    lowercase: /[a-z]/.test(password),
    number: /[0-9]/.test(password),
    special: /[!@#$%^&*]/.test(password),
  }
}

export default function Setup() {
  const navigate = useNavigate()
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [formData, setFormData] = useState({
    username: '',
    email: '',
    password: '',
    confirmPassword: '',
  })
  const requirements = checkPasswordRequirements(formData.password)
  const allRequirementsMet = Object.values(requirements).every(Boolean)
  const passwordsMatch = formData.password === formData.confirmPassword
  const allFieldsFilled = Object.values(formData).every((v) => v.trim() !== '')
  const canSubmit = allRequirementsMet && passwordsMatch && allFieldsFilled

  const handleInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const { name, value } = e.target
    setFormData((prev) => ({ ...prev, [name]: value }))
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!canSubmit) return

    setIsLoading(true)
    setError(null)

    try {
      // First, fetch CSRF token
      const setupCsrfToken = await fetchCSRFToken()

      const form = new FormData()
      form.append('username', formData.username)
      form.append('email', formData.email)
      form.append('password', formData.password)
      form.append('confirm_password', formData.confirmPassword)
      form.append('csrf_token', setupCsrfToken)

      const response = await fetch('/setup', {
        method: 'POST',
        body: form,
        credentials: 'include',
      })

      // Consume response body
      await response.text()

      // If setup was successful (response ok or redirected), go to login
      if (response.ok || response.redirected) {
        showToast.success('Account created successfully')
        // Clear any existing session by calling logout. /auth/logout is CSRF
        // protected, so the token has to be attached explicitly here - this is
        // a raw fetch, not the axios client that adds it via an interceptor.
        try {
          const csrfToken = await fetchCSRFToken()
          await fetch('/auth/logout', {
            method: 'POST',
            headers: { 'X-CSRFToken': csrfToken },
            credentials: 'include',
          })
        } catch {
          // Ignore logout errors
        }
        navigate('/login')
      } else {
        setError('Setup failed. Please try again.')
      }
    } catch (_err) {
      setError('Setup failed. Please check your connection and try again.')
    } finally {
      setIsLoading(false)
    }
  }

  return (
    <CentredSignInFrame>
      <section
        aria-label="Administrator account"
        className={cn(
          'w-full max-w-md border border-line bg-surface px-4 py-6 md:px-8 md:py-8',
          RULE
        )}
      >
        <form onSubmit={handleSubmit} className={FORM_STACK}>
          <div className="flex flex-col items-center gap-1 text-center">
            <img src="/logo.png" alt="OpenAlgo" className="mb-3 size-16" />
            <h1 className={cn(PANEL_TITLE, 'text-foreground')}>Create admin account</h1>
          </div>
          <div className={FIELD_STACK}>
            <Label htmlFor="username">Username</Label>
            <Input
              id="username"
              name="username"
              type="text"
              value={formData.username}
              onChange={handleInputChange}
              required
              disabled={isLoading}
              autoComplete="username"
              className={FIELD}
            />
          </div>

          <div className={FIELD_STACK}>
            <Label htmlFor="email">Email</Label>
            <Input
              id="email"
              name="email"
              type="email"
              autoComplete="email"
              value={formData.email}
              onChange={handleInputChange}
              required
              disabled={isLoading}
              className={FIELD}
            />
          </div>

          <div className={FIELD_STACK}>
            <Label htmlFor="password">Password</Label>
            <Input
              id="password"
              aria-describedby={
                formData.password && !allRequirementsMet ? 'password-help' : undefined
              }
              name="password"
              type="password"
              value={formData.password}
              onChange={handleInputChange}
              required
              disabled={isLoading}
              autoComplete="new-password"
              className={FIELD}
            />
            {formData.password && !allRequirementsMet && (
              <p id="password-help" className={cn(CAPTION, 'text-text-2')}>
                Use 8+ characters with uppercase, lowercase, a number and a symbol (!@#$%^&*).
              </p>
            )}
          </div>

          <div className={FIELD_STACK}>
            <Label htmlFor="confirmPassword">Confirm Password</Label>
            <Input
              id="confirmPassword"
              name="confirmPassword"
              type="password"
              value={formData.confirmPassword}
              onChange={handleInputChange}
              required
              disabled={isLoading}
              autoComplete="new-password"
              className={FIELD}
            />
            {formData.confirmPassword && !passwordsMatch && (
              <p role="alert" className={cn(CAPTION, 'text-loss')}>
                Passwords do not match
              </p>
            )}
          </div>

          {error && (
            <Alert variant="destructive">
              <CircleAlert aria-hidden="true" />
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          )}

          <Button type="submit" className={cn(ACTION, 'w-full')} disabled={!canSubmit || isLoading}>
            {isLoading ? (
              <>
                <Spinner />
                Creating Account...
              </>
            ) : (
              <>
                <Check />
                Create Account
              </>
            )}
          </Button>
        </form>
      </section>
    </CentredSignInFrame>
  )
}
