import { expect, test } from '@playwright/test'

test('local entry opens sign-in without marketing links', async ({ page }) => {
  await page.route('**/auth/check-setup', (route) =>
    route.fulfill({ json: { needs_setup: false } })
  )
  await page.route('**/auth/session-status', (route) =>
    route.fulfill({ json: { status: 'success', authenticated: false, logged_in: false } })
  )
  await page.goto('/')
  await expect(page).toHaveURL(/\/login$/)
  await expect(page.getByLabel('Username')).toBeVisible()
  await expect(page.locator('#password')).toBeVisible()
  await expect(page.locator('a[href="/reset-password"]')).toBeVisible()
  await expect(page.locator('a[href^="http"], a[href="/download"], a[href="/faq"]')).toHaveCount(0)
})

test('a fresh installation opens setup', async ({ page }) => {
  await page.route('**/auth/check-setup', (route) =>
    route.fulfill({ json: { needs_setup: true } })
  )
  await page.goto('/')
  await expect(page).toHaveURL(/\/setup$/)
})
