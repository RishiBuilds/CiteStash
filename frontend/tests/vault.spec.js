import { test, expect } from '@playwright/test'
import { execFileSync, spawn } from 'node:child_process'
import { once } from 'node:events'
import { mkdtempSync, mkdirSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { createInterface } from 'node:readline'

const markup = '<script>window.injected = true</script><img src="/attack" onerror="alert(1)">'
const body = 'Orion launch report. ' + markup + '\n' + 'Synthetic evidence. '.repeat(52) + 'Final line.'
const python = process.env.CITESTASH_PYTHON || 'python'
const cli = ['-c', 'from citestash.cli import main; raise SystemExit(main())']
let temp, server, url, token, notes

test.beforeAll(async () => {
  temp = mkdtempSync(join(tmpdir(), 'citestash-ui-'))
  const root = join(temp, 'Research')
  const vault = join(temp, 'vault')
  mkdirSync(root)
  notes = join(temp, 'Notes')
  mkdirSync(notes)
  writeFileSync(join(root, 'flight.md'), body)
  execFileSync(python, [...cli, 'import', root, '--vault', vault], { cwd: temp })
  // Closing stdin reaches the real interpreter even with Windows venv launchers.
  const fixture = [
    'import sys, threading, _thread',
    'from citestash.cli import main',
    'def shutdown():',
    '    sys.stdin.read()',
    '    _thread.interrupt_main()',
    'threading.Thread(target=shutdown, daemon=True).start()',
    'main()',
  ].join('\n')
  server = spawn(python, ['-c', fixture, 'serve', '--vault', vault, '--port', '0',
    '--root', root, '--root', notes], {
    cwd: temp, stdio: ['pipe', 'ignore', 'pipe'],
  })
  const lines = createInterface({ input: server.stderr })
  for await (const line of lines) {
    if (line.startsWith('http://127.0.0.1:')) url = line
    if (line.startsWith('Session token: ')) token = line.slice('Session token: '.length)
    if (url && token) break
  }
  if (!url || !token) throw new Error('Local test server failed to start')
})

test.afterAll(async () => {
  if (server && server.exitCode === null) {
    const done = once(server, 'exit')
    server.stdin.end()
    await done
  }
  if (temp && dirname(resolve(temp)) === resolve(tmpdir())) {
    rmSync(temp, { recursive: true, force: true, maxRetries: 3 })
  }
})

async function unlock(page) {
  await page.getByLabel('Session token').fill(token)
  await page.getByRole('button', { name: 'Unlock vault' }).click()
  await expect(page.getByRole('search')).toBeVisible()
}

test('same-origin shell uses fresh nonces, rejects foreign origins and keeps the API private', async ({ request }) => {
  const index = await request.get(url)
  expect(index.status()).toBe(200)
  const csp = index.headers()['content-security-policy']
  const nonce = csp.match(/'nonce-([^']+)'/)[1]
  expect(csp).toContain("default-src 'none'")
  expect(csp).toContain("connect-src 'self'")
  expect(csp).toContain("frame-ancestors 'none'")
  expect(csp).not.toMatch(/unsafe-|https?:|data:/)
  const html = await index.text()
  expect(html).toContain('nonce="' + nonce + '"')
  expect(html.includes(token)).toBe(false)
  expect((await request.get(url)).headers()['content-security-policy']).not.toBe(csp)
  expect((await request.get(url + '/api/session')).status()).toBe(401)
  expect((await request.get(url + '/api/search?q=Orion')).status()).toBe(401)
  expect((await request.get(url, { headers: { Origin: 'https://evil.invalid' } })).status()).toBe(403)
  expect((await request.get(url + '/assets/web.py')).status()).toBe(401)
})

test('session, cited search, inert full text, lock and refresh', async ({ page, context }) => {
  const requests = []
  const errors = []
  page.on('request', req => requests.push(req.url()))
  page.on('pageerror', error => errors.push(error.message))
  page.on('console', msg => {
    if (msg.text().includes('Content Security Policy')) errors.push(msg.text())
  })
  await context.route('**/*', route => new URL(route.request().url()).origin === url
    ? route.continue() : route.abort())
  await page.goto(url)
  const input = page.getByLabel('Session token')
  await input.fill('wrong')
  await page.getByRole('button', { name: 'Unlock vault' }).click()
  await expect(page.getByRole('alert')).toContainText('Invalid session token')
  await expect(input).toHaveValue('')
  await unlock(page)
  const field = page.getByLabel('Search your vault')
  await field.fill(token)
  await field.press('Enter')
  await expect(page.getByRole('alert')).toBeVisible()
  await field.fill('unrelated')
  await field.press('Enter')
  await expect(page.getByText('No matching passages')).toBeVisible()
  await field.fill('Orion')
  await page.getByRole('button', { name: 'Search', exact: true }).click()
  const hit = page.getByRole('button', { name: /Research\/flight.md/ })
  await expect(hit).toContainText('v1 · lines 1–2')
  await hit.click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.locator('.body')).toHaveText(body)
  expect(await dialog.locator('.body').textContent()).toBe(body)
  await expect(dialog.locator('code')).toHaveText(/^citestash:v1:[\da-f-]+:[\da-f-]+$/)
  await expect(dialog.locator('script, img')).toHaveCount(0)
  expect(await page.evaluate(() => Boolean(window.injected))).toBe(false)
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  expect(await context.storageState({ indexedDB: true })).toEqual({ cookies: [], origins: [] })
  expect(await page.evaluate(() => sessionStorage.length)).toBe(0)
  await page.getByRole('button', { name: 'Lock vault' }).click()
  await expect(input).toHaveValue('')
  await unlock(page)
  await page.reload()
  await expect(input).toHaveValue('')
  expect(requests.every(value => new URL(value).origin === url && !value.includes(token))).toBe(true)
  expect(requests.some(value => value.includes('/attack'))).toBe(false)
  expect(errors).toEqual([])
})

test('mobile layout and session expiry', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 760 })
  await page.goto(url)
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360)
  await unlock(page)
  await page.route('**/api/search?*', route => route.fulfill({ status: 401, json: {} }))
  await page.getByLabel('Search your vault').fill('Orion')
  await page.getByRole('button', { name: 'Search', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('Session expired')
  await expect(page.getByLabel('Session token')).toHaveValue('')
})

test('no authorized folders means no import controls', async ({ page }) => {
  await page.route('**/api/session', async route => {
    const response = await route.fetch()
    await route.fulfill({ response, json: { ...await response.json(), roots: [] } })
  })
  await page.goto(url)
  await unlock(page)
  await page.getByRole('button', { name: 'Import' }).click()
  await expect(page.getByText(/No authorized folders/)).toBeVisible()
  await expect(page.locator('main input, main select, main button')).toHaveCount(0)
})

test('authorized import, incomplete scan, recovery and historical citations', async ({ page, context }) => {
  const write = (name, data) => writeFileSync(join(notes, name), data)
  write('versions.txt', ('x'.repeat(2000) + '\n').repeat(20) + markup)
  write('retire.md', 'Retired evidence')
  write('prior.txt', 'Last good evidence')
  write('stable.txt', 'Stable evidence')

  const requests = []
  page.on('request', req => requests.push(req.url()))
  await page.goto(url)
  const session = page.waitForResponse('**/api/session')
  await unlock(page)
  const { roots, csrf_token: csrf } = await (await session).json()
  const button = name => page.getByRole('button', { name, exact: true })
  const navigate = name => button(name).click()
  await navigate('Import')
  const folder = page.getByLabel('Authorized folder')
  await expect(folder.locator('option')).toHaveText(['Research', 'Notes'])
  await folder.selectOption({ label: 'Notes' })
  let release
  const gate = new Promise(resolve => { release = resolve })
  const posts = []
  await page.route('**/api/import/*', async route => {
    posts.push(route.request())
    await gate
    await route.continue()
  })
  await button('Import folder').evaluate(el => { el.click(); el.click() })
  await expect.poll(() => posts.length).toBe(1)
  await navigate('History')
  await navigate('Import')
  await expect(button('Importing…')).toBeDisabled()
  await expect(folder).toBeDisabled()
  release()
  await expect(page.getByText('Scan complete')).toBeVisible()
  expect(posts).toHaveLength(1)
  expect(posts[0].method()).toBe('POST')
  expect(posts[0].url()).toBe(url + '/api/import/' + roots[1].id)
  expect(posts[0].headers()['x-csrf-token'] === csrf && !!csrf).toBe(true)
  expect(posts[0].postData()).toBeNull()
  const counts = page.locator('dd:first-of-type')
  await expect(counts).toHaveText(['4', '0', '0', '0', '0', '0'])
  write('versions.txt', 'Revised text')
  renameSync(join(notes, 'retire.md'), join(temp, 'retire.md'))
  write('prior.txt', Buffer.from([255]))
  write('broken.txt', Buffer.from([255]))
  write('unsupported.bin', 'ignored')
  await navigate('Import folder')
  await expect(page.getByRole('alert')).toContainText('Scan incomplete')
  await expect(page.getByRole('alert')).toContainText('No sources were marked deleted')
  await expect(counts).toHaveText(['0', '1', '1', '1', '2', '0'])
  await expect(page.locator('.issue').filter({ hasText: 'broken.txt' })).toContainText('invalid UTF-8')
  await expect(page.locator('.issue').filter({ hasText: 'unsupported.bin' })).toContainText('unsupported extension')
  await navigate('History')
  const filter = page.getByLabel('Source status')
  const source = name => page.locator('.source').filter({ hasText: name })
  await expect(source('retire.md')).toContainText('present')
  await filter.selectOption('failed')
  await expect(source('broken.txt')).toContainText('No saved version')
  await source('prior.txt').getByRole('button').click()
  await navigate('View passages')
  await page.locator('.hit').click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('Source failed')
  await expect(dialog.locator('.body')).toHaveText('Last good evidence')
  await navigate('Close passage')

  write('prior.txt', 'Last good evidence')
  write('broken.txt', 'Recovered')
  await navigate('Import')
  await navigate('Import folder')
  await expect(page.getByText('Scan complete')).toBeVisible()
  await expect(counts).toHaveText(['1', '0', '3', '1', '0', '1'])
  await page.setViewportSize({ width: 360, height: 760 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360)
  await navigate('History')
  await expect(page.getByText(/Saved extracts only/)).toBeVisible()
  await filter.selectOption('deleted')
  await source('retire.md').getByRole('button').click()
  await navigate('View passages')
  await page.locator('.hit').click()
  await expect(dialog).toContainText('Source deleted')
  await expect(dialog.locator('.body')).toHaveText('Retired evidence')
  await navigate('Close passage')
  await navigate('← All sources')
  await filter.selectOption('present')
  await source('versions.txt').getByRole('button').click()
  await expect(page.locator('article strong')).toHaveText(['Version 2', 'Version 1'])
  await page.locator('article').last().getByRole('button').click()
  await expect(page.locator('.hit')).toHaveCount(20)
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360)
  await navigate('Next')
  await expect(page.locator('.hit')).toHaveCount(1)
  await page.locator('.hit').last().click()
  await expect(dialog).toContainText('superseded')
  await expect(dialog.locator('.citation')).toHaveText('Notes/versions.txt · v1 · line 21')
  await expect(dialog.locator('code')).toHaveText(/^citestash:v1:/)
  await expect(dialog.locator('.body')).toHaveText(markup)
  await expect(page.locator('main img, dialog img, dialog script')).toHaveCount(0)
  expect(requests.every(value => !value.includes(token) && !value.includes(csrf) && !value.includes('/attack'))).toBe(true)
  expect(await context.storageState({ indexedDB: true })).toEqual({ cookies: [], origins: [] })
  expect(await page.evaluate(() => sessionStorage.length)).toBe(0)
})
