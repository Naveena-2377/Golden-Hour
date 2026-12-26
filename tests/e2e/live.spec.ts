// Live integration checks against the running API (served pack, live Claude intake) and helper dev server. No mock data.
// Requires: API on :8000 with keys in api/.env, helper dev server on :5173 (see scripts/start-local.ps1).
import { test, expect, type Page } from '@playwright/test';

const SPOT = { latitude: 12.9566556, longitude: 79.9432471, accuracy: 20 };
const SCENARIO = 'Two bikes collided. One person is hurt, not responding, not breathing normally, bleeding heavily.';

// Drives the real voice/text intake. Answers follow the scenario (No / heavy bleeding), stops at the result.
// Routine live tests do not spend Vakyam credits: speech requests are aborted (the app falls back to on-screen text).
// Real audio playback is checked only in audio.live.spec.ts, which is opt-in (LIVE_TTS=1).
async function blockSpeech(page: Page) {
  await page.route(/\/v2\/intake\/speak(-stream)?$/, (route) => route.abort());
}

async function runIntakeToResult(page: Page) {
  await blockSpeech(page);
  await page.goto('/');
  await page.getByTestId('start').click();
  await page.getByTestId('details-continue').click();
  await page.getByRole('textbox', { name: 'Or type here' }).fill(SCENARIO);
  await page.getByRole('button', { name: 'Send' }).click();
  const prefer = ['No', 'Heavy and not stopping', 'Yes'];
  for (let i = 0; i < 40; i++) {
    if (await page.getByTestId('urgency').isVisible().catch(() => false)) break;
    if (await page.getByTestId('dir-ask').isVisible().catch(() => false)) { await page.getByTestId('side-F').click(); continue; }
    const see = page.getByRole('button', { name: 'See the hospitals' });
    if (await see.isEnabled().catch(() => false)) { await see.click(); continue; }
    const region = page.getByRole('region', { name: 'Your answer' });
    let clicked = false;
    for (const label of prefer) {
      const btn = region.getByRole('button', { name: label, exact: true });
      if (await btn.isEnabled().catch(() => false)) { await btn.click(); clicked = true; break; }
    }
    if (!clicked) await page.waitForTimeout(1000);
  }
  await expect(page.getByTestId('urgency')).toHaveAttribute('data-colour', 'red');
}

test.describe('hospital directory (served pack)', () => {
  test('Find Hospitals lists the 120-hospital provisional directory with no placeholder names', async ({ page }) => {
    await page.goto('/');
    await page.getByTestId('home-find-hospitals').click();
    await expect(page.getByTestId('hospitals-list')).toBeVisible();
    await expect(page.getByTestId('hospital-row')).toHaveCount(120);
    const names = await page.getByTestId('hospital-row').allInnerTexts();
    expect(names.join('\n')).not.toMatch(/Sample /);
    await expect(page.getByTestId('evidence-provisional').first()).toBeVisible();
  });
});

test.describe('live assessment with GPS on corridor', () => {
  test.use({ geolocation: SPOT, permissions: ['geolocation'] });

  test('Red result recommends a served-pack hospital, labelled provisional', async ({ page }) => {
    await runIntakeToResult(page);
    const primary = page.getByTestId('hospital-primary');
    await expect(primary).toBeVisible();
    await expect(primary.getByTestId('evidence-provisional')).toBeVisible();
    await expect(page.getByTestId('hospital-name').first()).not.toContainText('Sample');
  });

  test('Way 1 lists ETA candidates from the served pack', async ({ page }) => {
    await runIntakeToResult(page);
    await page.getByTestId('choose-way1').click();
    await expect(page.getByTestId('way1-candidates')).toBeVisible();
    await expect(page.locator('[data-testid^="way1-cand-"]').first()).toBeVisible();
  });

  test('Way 2 draws an OSRM road route with markers and an ETA', async ({ page, context }) => {
    const routes: number[] = [];
    page.on('response', (r) => { if (r.url().includes('/route/v1/')) routes.push(r.status()); });
    await runIntakeToResult(page);
    await page.getByTestId('choose-way2').click();
    await expect(page.getByTestId('way2-title')).toBeVisible();
    await page.getByTestId('destination-card').locator('[data-testid^="dest-"]').first().click();
    // Keep a fresh GPS fix flowing (Playwright emits a static fix once; the app flags fixes older than ~15 s).
    let running = true;
    const refresh = (async () => { while (running) { await context.setGeolocation(SPOT).catch(() => {}); await page.waitForTimeout(4000); } })();
    try {
      await page.getByTestId('way2-start').click();
      await expect(page.getByTestId('nav-map')).toBeVisible();
      await expect.poll(() => routes.includes(200), { timeout: 45_000 }).toBe(true);
      await expect(page.locator('.leaflet-interactive').first()).toBeAttached({ timeout: 30_000 });
      expect(await page.locator('.leaflet-marker-icon').count()).toBeGreaterThanOrEqual(1);
      await expect(page.locator('body')).toContainText(/\d+\s*min\s*\(\d+(\.\d+)?\s*km\)/, { timeout: 30_000 });
    } finally {
      running = false; await refresh;
    }
  });
});

test.describe('routing error state (live app, OSRM blocked)', () => {
  test.use({ geolocation: SPOT, permissions: ['geolocation'] });
  test('when the road service is unreachable, navigation shows no false ETA and no page error', async ({ page, context }) => {
    const pageErrors: string[] = [];
    page.on('pageerror', (e) => pageErrors.push(e.message));
    await page.route(/router\.project-osrm\.org/, (route) => route.abort());
    await runIntakeToResult(page);
    await page.getByTestId('choose-way2').click();
    await page.getByTestId('destination-card').locator('[data-testid^="dest-"]').first().click();
    let running = true;
    const refresh = (async () => { while (running) { await context.setGeolocation(SPOT).catch(() => {}); await page.waitForTimeout(4000); } })();
    try {
      await page.getByTestId('way2-start').click();
      await expect(page.getByTestId('nav-map')).toBeVisible();
      await page.waitForTimeout(8000);
      await expect(page.locator('body')).not.toContainText(/\d+\s*min\s*\(\d+(\.\d+)?\s*km\)/);
      expect(pageErrors).toEqual([]);
    } finally {
      running = false; await refresh;
    }
  });
});

test.describe('off corridor (served pack)', () => {
  test.use({ geolocation: { latitude: 13.5, longitude: 80.5, accuracy: 20 }, permissions: ['geolocation'] });
  test('off-corridor GPS says so and offers no hospital', async ({ page }) => {
    await blockSpeech(page);
    await page.goto('/');
    await page.getByTestId('start').click();
    await page.getByTestId('details-continue').click();
    // The GPS fix decides coverage. Off-corridor shows the NH-48 notice and offers no hospital.
    await expect(page.getByText('not on the NH-48 road', { exact: false })).toBeVisible({ timeout: 60_000 });
    await expect(page.getByTestId('hospital-primary')).toHaveCount(0);
  });
});

test.describe('desktop layout and console (live)', () => {
  test.use({ viewport: { width: 1366, height: 768 }, isMobile: false, hasTouch: false });
  test('desktop: home and hospital directory fit the viewport; no page errors; console errors reported', async ({ page }) => {
    const pageErrors: string[] = []; const consoleErrors: string[] = [];
    page.on('pageerror', (e) => pageErrors.push(e.message));
    page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(m.text().slice(0, 160)); });
    await page.goto('/');
    await expect(page.getByTestId('start')).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.getByTestId('home-find-hospitals').click();
    await expect(page.getByTestId('hospital-row')).toHaveCount(120);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    console.log('DESKTOP console errors:', JSON.stringify(consoleErrors));
    expect(pageErrors).toEqual([]);
  });
});

test.describe('Gap Map on the single URL (live API)', () => {
  test('/gaps/ renders live red-day gap data from the same origin', async ({ page }) => {
    const pageErrors: string[] = [];
    page.on('pageerror', (e) => pageErrors.push(e.message));
    await page.goto('/gaps/');
    await expect(page.getByText('Data source: Live API')).toBeVisible({ timeout: 30_000 });
    await expect(page.getByText(/Worst gap/)).toBeVisible();
    await expect(page.getByText(/COORDINATES ARE OSM CANDIDATES|Coordinates are OSM candidates/i)).toBeVisible();
    expect(pageErrors).toEqual([]);
  });
});
