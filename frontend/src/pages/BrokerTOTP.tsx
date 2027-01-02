import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, CircleAlert, Shield, TriangleAlert } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { fetchCSRFToken } from '@/api/client'
import { syncBrokerSession } from '@/components/auth/AuthSync'
import { BrokerAuthSignOut } from '@/components/auth/BrokerAuthSignOut'
import { MarkTile, PlateTitle, SignInFrame, SignInSplit } from '@/components/sign-in/SignInFrame'
import { ACTION, CAPTION, FIELD, FIELD_STACK, FORM_STACK } from '@/components/sign-in/signInStyles'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Spinner } from '@/components/ui/page-loader'
import { startBrokerLogin } from '@/lib/brokerProfiles'
import { readJsonReply } from '@/lib/jsonReply'
import { forgetSignIn, savedSignIns } from '@/lib/signIn'
import { cn } from '@/lib/utils'
import { useAuthStore } from '@/stores/authStore'
import { showToast } from '@/utils/toast'

// Field configuration type
interface FieldConfig {
  name: string
  label: string
  type: string
  placeholder: string
  pattern?: string
  maxLength?: number
  inputMode?: 'numeric' | 'text' | 'tel'
  prefix?: string
  hint?: string
  optional?: boolean
}

interface BrokerConfig {
  fields: FieldConfig[]
  callbackUrl?: string
  warning?: string
  hiddenFields?: Record<string, string>
}

// Broker-specific field configurations
const brokerFields: Record<string, BrokerConfig> = {
  angel: {
    fields: [
      { name: 'userid', label: 'Client ID', type: 'text', placeholder: 'Enter your Client ID' },
      { name: 'pin', label: 'PIN', type: 'password', placeholder: 'Enter your PIN (min 4 digits)' },
      {
        name: 'totp',
        label: 'TOTP',
        type: 'text',
        placeholder: 'Enter 6-digit TOTP',
        maxLength: 6,
        pattern: '[0-9]{6}',
        inputMode: 'numeric',
        hint: 'Get TOTP from your authenticator app',
      },
    ],
    callbackUrl: '/angel/callback',
  },
  kotak: {
    fields: [
      {
        name: 'mobile',
        label: 'Mobile Number',
        type: 'tel',
        placeholder: 'Enter 10-digit mobile number',
        maxLength: 10,
        pattern: '[0-9]{10}',
        inputMode: 'numeric',
        prefix: '+91',
        hint: 'Mobile number registered with Kotak NEO',
      },
      {
        name: 'mpin',
        label: 'MPIN',
        type: 'password',
        placeholder: 'Enter 6-digit MPIN',
        maxLength: 6,
        pattern: '[0-9]{6}',
        inputMode: 'numeric',
      },
      {
        name: 'totp',
        label: 'TOTP Code',
        type: 'text',
        placeholder: 'Enter 6-digit TOTP',
        maxLength: 6,
        pattern: '[0-9]{6}',
        inputMode: 'numeric',
      },
    ],
    callbackUrl: '/kotak/callback',
    warning:
      'Make sure TOTP is registered in your Kotak NEO mobile app. Go to Settings > Security > Enable TOTP.',
  },
  shoonya: {
    fields: [
      { name: 'userid', label: 'User ID', type: 'text', placeholder: 'Enter your User ID' },
      { name: 'password', label: 'Password', type: 'password', placeholder: 'Enter your Password' },
      {
        name: 'totp',
        label: 'TOTP',
        type: 'password',
        placeholder: 'Enter 6-digit TOTP',
        maxLength: 6,
        pattern: '[0-9]{6}',
        inputMode: 'numeric',
        hint: 'Get TOTP from your authenticator app',
      },
    ],
    callbackUrl: '/shoonya/callback',
  },
  default: {
    fields: [
      { name: 'userid', label: 'User ID', type: 'text', placeholder: 'Enter your User ID' },
      { name: 'password', label: 'Password', type: 'password', placeholder: 'Enter your Password' },
      {
        name: 'totp',
        label: 'TOTP',
        type: 'text',
        placeholder: 'Enter 6-digit TOTP',
        maxLength: 6,
        pattern: '[0-9]{6}',
        inputMode: 'numeric',
      },
    ],
  },
}

const brokerNames: Record<string, string> = {
  angel: 'Angel One',
  kotak: 'Kotak NEO',
  shoonya: 'Shoonya',
}

/** Brokers whose details can be saved, so that only the code is asked for. */
const SAVES_DETAILS = new Set(['angel', 'kotak'])
const SAVED_KEY = ['saved-sign-ins'] as const

/** A link in the footer line: 44 tall on touch widths. */
const FOOTER_LINK =
  'inline-flex h-11 items-center gap-1 rounded-sm text-text-2 hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring md:h-auto'

export default function BrokerTOTP() {
  const { broker } = useParams<{ broker: string }>()
  const navigate = useNavigate()
  const { login } = useAuthStore()
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [formData, setFormData] = useState<Record<string, string>>({})

  const queryClient = useQueryClient()
  const [remember, setRemember] = useState(false)
  // The trader chose to type the details again, such as after a new MPIN.
  const [typing, setTyping] = useState(false)
  const savable = broker !== undefined && SAVES_DETAILS.has(broker)
  const saved = useQuery({
    queryKey: SAVED_KEY,
    queryFn: savedSignIns,
    enabled: savable,
    retry: false,
  })
  const codeOnly = savable && !typing && saved.data?.brokers.includes(broker) === true

  const config = (broker && brokerFields[broker]) || brokerFields.default
  const fields = codeOnly ? config.fields.filter(({ name }) => name === 'totp') : config.fields
  const brokerName = broker ? brokerNames[broker] || broker : 'Broker'

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setIsLoading(true)
    setError(null)

    // Validate broker parameter
    if (!broker) {
      setError('Invalid broker selected.')
      setIsLoading(false)
      return
    }

    // Validate required fields (skip optional fields)
    const requiredFields = fields.filter((f) => !f.optional).map((f) => f.name)
    const missingFields = requiredFields.filter((f) => !formData[f]?.trim())
    if (missingFields.length > 0) {
      setError('Please fill in all required fields.')
      setIsLoading(false)
      return
    }

    try {
      // This page can open straight after the sign-in, before a broker login was started.
      if (savable) {
        const started = await startBrokerLogin(broker)
        if (started.error !== undefined) {
          setError(started.error)
          return
        }
        if (started.url === '/dashboard') {
          window.location.href = started.url
          return
        }
      }
      const csrfToken = await fetchCSRFToken()

      const form = new FormData()

      // Add form fields
      if (codeOnly) form.append('use_saved', '1')
      else if (savable && remember) form.append('remember', '1')
      Object.entries(formData).forEach(([key, value]) => {
        if (codeOnly && key !== 'totp') return
        // Special handling for Kotak mobile - add +91 prefix
        if (broker === 'kotak' && key === 'mobile') {
          form.append(key, `+91${value.trim()}`)
        } else {
          form.append(key, value.trim())
        }
      })

      // Add hidden fields if any
      if (config.hiddenFields) {
        Object.entries(config.hiddenFields).forEach(([key, value]) => {
          form.append(key, value)
        })
      }

      form.append('csrf_token', csrfToken)

      // Use custom callback URL or default pattern
      const callbackUrl = config.callbackUrl || `/${broker}/callback`

      const response = await fetch(callbackUrl, {
        method: 'POST',
        body: form,
        credentials: 'include',
      })

      // A sign-in succeeded only when the server says so: a reply can come back
      // with status 200 and an error in its body, and a failed status is never
      // a success whatever the body says.
      const data = await readJsonReply(response)

      if (data.status === 'success') {
        login(formData.userid || formData.mobile || '', broker || '')
        // No page reload follows, so load the API key, capabilities and app
        // mode now; without the key every order ticket stays disabled.
        if (!(await syncBrokerSession())) {
          setError(
            'Signed in, but OpenAlgo could not load the session, so orders stay disabled. Reload the page to finish.'
          )
          return
        }
        showToast.success('Authentication successful')
        navigate('/dashboard')
      } else {
        setError(data.message || 'Authentication failed. Please try again.')
        // A code works once, so the next try needs a new one.
        setFormData((prev) => ({ ...prev, totp: '' }))
      }
    } catch {
      setError('Authentication failed. Please check your credentials and try again.')
    } finally {
      setIsLoading(false)
    }
  }

  const handleForget = async () => {
    if (!broker) return
    setIsLoading(true)
    let refusal: string | null
    try {
      refusal = await forgetSignIn(broker)
    } finally {
      setIsLoading(false)
    }
    setError(refusal)
    if (refusal === null) await queryClient.invalidateQueries({ queryKey: SAVED_KEY })
  }

  const handleInputChange = (name: string, value: string, field: FieldConfig) => {
    // Apply input filtering based on field type
    let filteredValue = value

    if (field.inputMode === 'numeric') {
      filteredValue = value.replace(/\D/g, '')
    }

    if (field.maxLength) {
      filteredValue = filteredValue.slice(0, field.maxLength)
    }

    setFormData((prev) => ({ ...prev, [name]: filteredValue }))
  }

  if (savable && saved.isLoading) {
    return (
      <SignInFrame>
        <Spinner size={32} aria-hidden={false} aria-label="Loading" />
      </SignInFrame>
    )
  }

  return (
    <SignInFrame>
      <SignInSplit
        head={
          <div className="flex flex-col gap-4 lg:gap-6">
            <Button
              variant="ghost"
              className="-ml-2.5 h-11 w-fit text-text-2 lg:h-8"
              onClick={() => navigate('/broker')}
            >
              <ArrowLeft />
              Back
            </Button>
            <div className="flex flex-col gap-3 lg:gap-4">
              {/* The tile sits before the title on a phone and above it from 1024. */}
              <div className="flex items-center gap-3 lg:flex-col lg:items-start lg:gap-6">
                <MarkTile icon={Shield} />
                <PlateTitle as="div">{brokerName} Login</PlateTitle>
              </div>
            </div>
          </div>
        }
        panel={
          <div className="flex flex-col gap-6">
            {/* Warning Alert if present */}
            {config.warning && !codeOnly && (
              <Alert variant="warning">
                <TriangleAlert />
                <AlertDescription>{config.warning}</AlertDescription>
              </Alert>
            )}

            <form onSubmit={handleSubmit} className={FORM_STACK}>
              {fields.map((field) => (
                <div key={field.name} className={FIELD_STACK}>
                  <Label htmlFor={field.name}>
                    {field.label}
                    {field.optional && (
                      <span className="ml-1 font-normal text-text-3">(optional)</span>
                    )}
                  </Label>
                  <div className="relative">
                    {field.prefix && (
                      <span className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 font-mono text-sm text-text-2">
                        {field.prefix}
                      </span>
                    )}
                    <Input
                      id={field.name}
                      type={field.type}
                      inputMode={field.inputMode}
                      placeholder={field.placeholder}
                      value={formData[field.name] || ''}
                      onChange={(e) => handleInputChange(field.name, e.target.value, field)}
                      required={!field.optional}
                      disabled={isLoading}
                      maxLength={field.maxLength}
                      pattern={field.pattern}
                      autoComplete={
                        field.type === 'password'
                          ? 'current-password'
                          : field.inputMode === 'numeric'
                            ? 'one-time-code'
                            : 'off'
                      }
                      className={cn(
                        FIELD,
                        field.prefix && 'pl-12',
                        // Codes and phone numbers are figures: mono, so each digit sits in its column.
                        (field.inputMode === 'numeric' || field.inputMode === 'tel') &&
                          'font-mono placeholder:font-sans'
                      )}
                    />
                  </div>
                  {field.hint && <p className={CAPTION}>{field.hint}</p>}
                </div>
              ))}

              {savable && !codeOnly ? (
                <div className="flex items-start gap-3">
                  <Checkbox
                    id="remember"
                    className="mt-0.5"
                    checked={remember}
                    onCheckedChange={(on) => setRemember(on === true)}
                    disabled={isLoading}
                  />
                  <Label htmlFor="remember" className="leading-5 font-normal">
                    Save these details, so that next time only the code is asked for
                  </Label>
                </div>
              ) : null}

              {error && (
                <Alert variant="destructive">
                  <CircleAlert />
                  <AlertDescription>{error}</AlertDescription>
                </Alert>
              )}

              <Button type="submit" className={cn(ACTION, 'w-full')} disabled={isLoading}>
                {isLoading ? (
                  <>
                    <Spinner />
                    Authenticating...
                  </>
                ) : (
                  <>
                    <Shield />
                    Authenticate
                  </>
                )}
              </Button>
            </form>

            <div className="flex flex-col gap-3 text-sm leading-5">
              {codeOnly ? (
                <div className="flex flex-wrap items-center gap-x-4 gap-y-0">
                  <button
                    type="button"
                    className={FOOTER_LINK}
                    disabled={isLoading}
                    onClick={() => setTyping(true)}
                  >
                    Use other details
                  </button>
                  <button
                    type="button"
                    className={FOOTER_LINK}
                    disabled={isLoading}
                    onClick={handleForget}
                  >
                    Forget saved details
                  </button>
                </div>
              ) : null}
              <div className="flex flex-wrap items-center gap-x-4 gap-y-0">
                <Link to="/broker" className={FOOTER_LINK}>
                  <ArrowLeft aria-hidden="true" className="size-3.5" />
                  Back to Broker Selection
                </Link>
                <BrokerAuthSignOut className="h-11 md:h-auto" />
              </div>
            </div>
          </div>
        }
      />
    </SignInFrame>
  )
}
