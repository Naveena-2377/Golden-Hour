// Live config: runs against the running single-URL website (http://127.0.0.1:8000). Start it with scripts/start-local.ps1.
import { defineConfig, devices } from '@playwright/test';

export default defineConfig({
  testDir: '.',
  testMatch: /live\.spec\.ts$/,
  timeout: 90_000,
  // BASE_URL can point at the LAN, e.g. https://192.168.1.5:8443. Self-signed local CA: set IGNORE_HTTPS_ERRORS=1 for that run only.
  // With IGNORE_HTTPS_ERRORS=1 (LAN https runs only) the browser also ignores the local CA error, so the service worker can register in the test.
  use: {
    baseURL: process.env.BASE_URL ?? 'http://127.0.0.1:8000',
    ignoreHTTPSErrors: process.env.IGNORE_HTTPS_ERRORS === '1',
    launchOptions: { args: process.env.IGNORE_HTTPS_ERRORS === '1' ? ['--ignore-certificate-errors'] : [] },
    ...devices['Pixel 5'],
  },
  webServer: undefined,
});
