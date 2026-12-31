import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './tests',
  workers: 1,
  use: {
    channel: process.env.CITESTASH_BROWSER || undefined,
    serviceWorkers: 'block',
  },
})
