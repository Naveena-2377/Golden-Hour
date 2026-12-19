// OWNER: M4 (M1 pairs on Tamil/320 px). M4-12. NOT YET RUN in the authoring sandbox (no browser download): run `pnpm e2e` locally and fix selectors if any drift.
import { test, expect, type Page } from '@playwright/test';

const SPOT = { latitude: 12.945, longitude: 80.065, accuracy: 20 };       // sample pack P0420F
const has108 = async (p: Page) => { await expect(p.getByTestId('call-108')).toHaveAttribute('href', 'tel:108'); await expect(p.getByTestId('call-112')).toHaveAttribute('href', 'tel:112'); await expect(p.getByTestId('demo-banner')).toBeVisible(); };
const noHScroll = async (p: Page) => expect(await p.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);

test.describe('flight mode after first load (acceptance 1)', () => {
  test.use({ geolocation: SPOT, permissions: ['geolocation'] });
  test('Red suggestion works fully offline', async ({ page, context }) => {
    await page.goto('/'); await expect(page.getByTestId('start')).toBeVisible();
    await page.evaluate(() => navigator.serviceWorker.ready);               // SW installed + shell precached
    await page.reload(); await expect(page.getByTestId('start')).toBeVisible();   // let the pack be stored once
    await context.setOffline(true);
    await page.reload(); await expect(page.getByTestId('start')).toBeVisible();
    await page.getByTestId('start').click(); await has108(page);
    await page.getByTestId('answer-one').click(); await page.getByTestId('answer-yes').click();
    await page.getByTestId('tile-T07').click(); await page.getByTestId('q4-continue').click();
    await expect(page.getByTestId('urgency')).toHaveAttribute('data-colour', 'red');
    await expect(page.getByTestId('hospital-primary')).toHaveAttribute('data-hospital', 'H001');
    await expect(page.getByTestId('hospital-primary').getByTestId('verification')).toContainText('Designated, not currently verified');
    await has108(page);
  });
});

test.describe('GPS denied', () => {
  test.use({ permissions: [] });
  test('goes to kilometre entry and still reaches a result', async ({ page }) => {
    await page.goto('/'); await page.getByTestId('start').click();
    await expect(page.getByTestId('loc-problem')).toBeVisible();
    await page.getByTestId('answer-two').click();
    await expect(page.getByTestId('km-input')).toBeVisible(); await has108(page);
    await page.getByTestId('km-input').fill('42'); await page.getByTestId('dir-F').click(); await page.getByTestId('km-submit').click();
    await expect(page.getByTestId('hospital-primary')).toBeVisible();
  });
});

test.describe('off corridor', () => {
  test.use({ geolocation: { latitude: 13.5, longitude: 80.5, accuracy: 20 }, permissions: ['geolocation'] });
  test('says so, keeps 108/112, suggests nothing', async ({ page }) => {
    await page.goto('/'); await page.getByTestId('start').click(); await page.getByTestId('answer-two').click();
    await expect(page.getByTestId('offcoverage-title')).toBeVisible(); await has108(page);
    await expect(page.getByTestId('hospital-primary')).toHaveCount(0);
  });
});

test.describe('Tamil at 320 px', () => {
  test.use({ viewport: { width: 320, height: 568 }, geolocation: SPOT, permissions: ['geolocation'] });
  test('toggle keeps answers; no horizontal scroll on any screen; 108/112 visible', async ({ page }) => {
    await page.goto('/'); await noHScroll(page);
    await page.getByTestId('lang-switch').click(); await expect(page.locator('html')).toHaveAttribute('lang', 'ta'); await noHScroll(page);
    await page.getByTestId('start').click(); await page.getByTestId('answer-one').click(); await page.getByTestId('answer-yes').click();
    await noHScroll(page); await has108(page);                                  // Q4 tile grid in Tamil
    await page.getByTestId('lang-switch').click(); await expect(page.getByTestId('progress')).toHaveText('Question 3');
    await page.getByTestId('lang-switch').click();
    await page.getByTestId('tile-T04').click(); await page.getByTestId('q4-continue').click();
    await expect(page.getByTestId('urgency')).toBeVisible(); await noHScroll(page);
    await page.getByTestId('handover').click(); await noHScroll(page); await has108(page);
  });
});

test('every touch target is at least 48 px tall on the question screens', async ({ page }) => {
  await page.goto('/'); await page.getByTestId('start').click();
  for (const b of await page.locator('main button, .footer-actions button, .footer-actions a').all()) {
    const box = await b.boundingBox(); if (box) expect(box.height, await b.innerText()).toBeGreaterThanOrEqual(47.5);
  }
});
