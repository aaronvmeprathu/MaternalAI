import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './e2e',
  timeout: 300_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  reporter: [['list']],
  outputDir: '../verification/playwright-results',
  use: {
    baseURL: process.env.E2E_BASE_URL || 'http://127.0.0.1:5188',
    browserName: 'chromium',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'off',
  },
})
