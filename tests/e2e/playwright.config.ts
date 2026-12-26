// OWNER: M4. Runs against the production build (service worker only exists in a build): `pnpm --filter helper build` then `pnpm e2e`.
import { defineConfig, devices } from '@playwright/test';

export default defineConfig({
  testDir: '.', testIgnore: /live\.spec\.ts$/, timeout: 30_000, retries: process.env.CI ? 1 : 0, reporter: [['list']],
  use: { baseURL: 'http://localhost:4173', ...devices['Pixel 5'], serviceWorkers: 'allow' },
  webServer: { command: 'pnpm --filter helper preview --port 4173 --strictPort', url: 'http://localhost:4173', reuseExistingServer: !process.env.CI, cwd: '../..' },
});
