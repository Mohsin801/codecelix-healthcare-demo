import { randomBytes } from 'node:crypto'
import { defineConfig } from '@playwright/test'

// New staff passwords for every run, so none is written in the code. The test processes inherit
// them from here, and the test server gets them below.
process.env.E2E_STAFF_PASSWORD ??= randomBytes(12).toString('hex')
const password = process.env.E2E_STAFF_PASSWORD

// What Chrome gives a page on the demo laptop: 1920 x 1080 at 150%, minus the toolbars.
const DESKTOP = { width: 1280, height: 590 }
const MOBILE = { width: 360, height: 740 }

/** Uses the Chrome that is already installed. Two workers at most: the laptop has 8 GB of RAM. */
export default defineConfig({
  testDir: 'e2e',
  outputDir: 'e2e-results',
  workers: 2,
  fullyParallel: true,
  // Generous, because other programs may keep the laptop busy.
  timeout: 60_000,
  expect: { timeout: 15_000 },
  reporter: 'list',
  use: {
    baseURL: 'http://127.0.0.1:8020',
    channel: 'chrome',
    screenshot: 'only-on-failure',
    // Buttons can be pressed at once, instead of after their animation.
    contextOptions: { reducedMotion: 'reduce' },
  },
  projects: [
    { name: 'staff', testMatch: 'staff.spec.ts', use: { locale: 'en-US', viewport: DESKTOP } },
    { name: 'voice-en', testMatch: 'voice.spec.ts', use: { locale: 'en-US', viewport: DESKTOP } },
    {
      name: 'voice-mobile-ar',
      testMatch: 'voice.spec.ts',
      use: { locale: 'ar-AE', viewport: MOBILE, hasTouch: true },
    },
    { name: 'desktop-en', testMatch: 'chat.spec.ts', use: { locale: 'en-US', viewport: DESKTOP } },
    {
      name: 'mobile-ar',
      testMatch: 'chat.spec.ts',
      use: { locale: 'ar-AE', viewport: MOBILE, hasTouch: true },
    },
    {
      name: 'desktop-ar',
      testMatch: 'chat.spec.ts',
      use: { locale: 'ar-AE', viewport: DESKTOP },
      grep: /@all/,
    },
    {
      name: 'mobile-en',
      testMatch: 'chat.spec.ts',
      use: { locale: 'en-US', viewport: MOBILE, hasTouch: true },
      grep: /@all/,
    },
  ],
  webServer: {
    command: 'uv run --no-sync python -m tests.e2e_server',
    cwd: '../backend',
    env: { STAFF_ACCOUNTS: `sara:${password}-s,omar:${password}-o` },
    url: 'http://127.0.0.1:8020/health',
    timeout: 60_000,
  },
})
