// OWNER: M4. Runs against the production build (service worker only exists in a build): `pnpm --filter helper build` then `pnpm e2e`.
// Updated for the v2 flow (landing -> details -> voice assessment -> recommended care). Selectors follow the data-testid values in web/helper/src.
import { test, expect, type Page } from '@playwright/test';

const SPOT = { latitude: 12.9566556, longitude: 79.9432471, accuracy: 20 };       // sample pack P0420F (lat/lon as in web/helper/public/packs/corridor-x.json)
const SIM_108 = 'This is a simulation. Calling 108 will connect to the real emergency service once Golden Hour is scalable and authorised.';
// Call 108 is always visible; it opens the simulation popup and never a tel: link.
const has108 = async (p: Page) => {
  await expect(p.getByTestId('call-108')).toBeVisible();
  await expect(p.getByTestId('call-112')).toBeVisible();
  await expect(p.getByTestId('demo-banner')).toBeVisible();
  await expect(p.locator('a[href^="tel:"]')).toHaveCount(0);
};
const noHScroll = async (p: Page) => expect(await p.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
// The direction question appears when the fix sits between two directions. Answer forward when it is asked.
const pickSideIfAsked = async (p: Page) => { if (await p.getByTestId('dir-ask').isVisible()) await p.getByTestId('side-F').click(); };

test.describe('flight mode after first load (acceptance 1)', () => {
  test.use({ geolocation: SPOT, permissions: ['geolocation'] });
  test('Red suggestion works fully offline', async ({ page, context }) => {
    await page.goto('/'); await expect(page.getByTestId('start')).toBeVisible();
    await page.evaluate(() => navigator.serviceWorker.ready);               // SW installed + shell precached
    await page.reload(); await expect(page.getByTestId('start')).toBeVisible();   // let the pack be stored once
    await context.setOffline(true);
    await page.reload(); await expect(page.getByTestId('start')).toBeVisible();
    await page.getByTestId('start').click(); await page.getByTestId('details-continue').click(); await has108(page);
    await page.getByTestId('answer-one').click(); await page.getByTestId('answer-yes').click();
    await page.getByTestId('tile-T07').click(); await page.getByTestId('q4-continue').click();
    await pickSideIfAsked(page);
    await expect(page.getByTestId('urgency')).toHaveAttribute('data-colour', 'red');
    // H119 is the nearest Level 1 hospital in the current bundled pack (corridor-x.json). Update when the pack changes.
    await expect(page.getByTestId('hospital-primary')).toHaveAttribute('data-hospital', 'H119');
    await expect(page.getByTestId('hospital-primary').getByTestId('verification')).toContainText('Not live-verified');
    await expect(page.getByTestId('recommended-badge')).toHaveText('Recommended');
    await has108(page);
  });
});

test.describe('GPS denied', () => {
  test.use({ permissions: [] });
  test('goes to kilometre entry and still reaches a result', async ({ page }) => {
    await page.goto('/'); await page.getByTestId('start').click(); await page.getByTestId('details-continue').click();
    await expect(page.getByTestId('loc-problem')).toBeVisible();
    await page.getByTestId('answer-two').click();
    await expect(page.getByTestId('km-submit')).toBeAttached(); await has108(page);
    // The entry screen offers landmarks and a direction (the km field is the fallback when no landmark fits).
    await page.getByTestId('landmark-14').click(); await page.getByTestId('dir-F').click(); await page.getByTestId('km-submit').click();
    await expect(page.getByTestId('hospital-primary')).toBeVisible();
  });
});

test.describe('off corridor', () => {
  test.use({ geolocation: { latitude: 13.5, longitude: 80.5, accuracy: 20 }, permissions: ['geolocation'] });
  test('says so, keeps 108/112, suggests nothing', async ({ page }) => {
    await page.goto('/'); await page.getByTestId('start').click(); await page.getByTestId('details-continue').click(); await page.getByTestId('answer-two').click();
    await expect(page.getByTestId('offcoverage-title')).toBeVisible(); await has108(page);
    await expect(page.getByTestId('hospital-primary')).toHaveCount(0);
  });
});

test.describe('Tamil at 320 px', () => {
  test.use({ viewport: { width: 320, height: 568 }, geolocation: SPOT, permissions: ['geolocation'] });
  test('language switch keeps answers; no horizontal scroll on any screen; 108/112 visible', async ({ page }) => {
    await page.goto('/'); await noHScroll(page);
    await page.getByTestId('start').click(); await page.getByTestId('details-continue').click(); await noHScroll(page);
    await page.getByTestId('answer-one').click(); await page.getByTestId('answer-yes').click();
    await noHScroll(page); await has108(page);                                  // Q4 tile grid
    await page.getByTestId('lang-select').selectOption('ta'); await expect(page.locator('html')).toHaveAttribute('lang', 'ta'); await noHScroll(page);
    await expect(page.getByTestId('progress')).toHaveText('கேள்வி 4');
    await page.getByTestId('lang-select').selectOption('en');
    await expect(page.getByTestId('progress')).toHaveText('Question 4');
    await page.getByTestId('tile-T04').click(); await page.getByTestId('q4-continue').click();
    await pickSideIfAsked(page);
    await expect(page.getByTestId('urgency')).toBeVisible(); await noHScroll(page);
    await page.getByTestId('choose-way1').click(); await noHScroll(page); await has108(page);
    await page.getByTestId('open-handover').click(); await noHScroll(page); await has108(page);
  });

  test('the call popup shows the exact simulation text and closes', async ({ page }) => {
    await page.goto('/'); await page.getByTestId('call-108').click();
    await expect(page.getByTestId('sim-text')).toHaveText(SIM_108);
    await page.getByTestId('sim-close').click();
    await expect(page.getByTestId('sim-dialog')).toHaveCount(0);
  });
});
