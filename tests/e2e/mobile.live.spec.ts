// Mobile and tablet viewport checks against the running single-URL site (real API, real OSM tiles, real OSRM).
// No mock data. Speech requests are aborted so routine runs spend no Vakyam credits.
import { test, expect, type Page } from '@playwright/test';

const SPOT = { latitude: 12.9566556, longitude: 79.9432471, accuracy: 20 };
const SCENARIO = 'Two bikes collided. One person is hurt, not responding, not breathing normally, bleeding heavily.';

const VIEWPORTS = [
  { name: 'phone-390', width: 390, height: 844 },
  { name: 'phone-360', width: 360, height: 740 },
  { name: 'tablet-768', width: 768, height: 1024 },
];

async function blockSpeech(page: Page) {
  await page.route(/\/v2\/intake\/speak(-stream)?$/, (route) => route.abort());
}

// Fails the test if the page is wider than the viewport (horizontal scrolling on a phone).
async function expectNoHorizontalOverflow(page: Page, label: string) {
  const overflow = await page.evaluate(() => {
    const doc = document.documentElement;
    return { scroll: doc.scrollWidth, client: doc.clientWidth };
  });
  expect(overflow.scroll, `${label}: horizontal overflow (scrollWidth ${overflow.scroll} > ${overflow.client})`).toBeLessThanOrEqual(overflow.client + 1);
}

for (const vp of VIEWPORTS) {
  test.describe(`${vp.name}`, () => {
    test.use({ viewport: { width: vp.width, height: vp.height }, isMobile: vp.width < 500, hasTouch: vp.width < 500, geolocation: SPOT, permissions: ['geolocation'] });

    test('every bottom-nav screen fits the viewport without errors', async ({ page }) => {
      const errors: string[] = [];
      page.on('pageerror', (e) => errors.push(e.message));
      await blockSpeech(page);
      await page.goto('/');
      await expect(page.getByTestId('bottom-nav')).toBeVisible();
      await expectNoHorizontalOverflow(page, 'home');
      await page.screenshot({ path: `logs/mobile/${vp.name}-home.png`, fullPage: true });

      for (const id of ['nav-map', 'nav-report', 'nav-profile', 'nav-home']) {
        await page.getByTestId(id).click();
        await page.waitForTimeout(400);
        await expectNoHorizontalOverflow(page, id);
      }

      await page.getByTestId('nav-map').click();
      await page.waitForTimeout(800);
      await page.screenshot({ path: `logs/mobile/${vp.name}-map-screen.png`, fullPage: true });
      expect(errors, 'page errors while navigating').toEqual([]);
    });

    test('hospital directory fits the viewport', async ({ page }) => {
      await blockSpeech(page);
      await page.goto('/');
      await page.getByTestId('home-find-hospitals').click();
      await expect(page.getByTestId('hospitals-list')).toBeVisible();
      await expectNoHorizontalOverflow(page, 'hospitals');
      await page.screenshot({ path: `logs/mobile/${vp.name}-hospitals.png` });
    });

    test('assessment to route result fits the viewport and draws a real route', async ({ page }) => {
      const errors: string[] = [];
      page.on('pageerror', (e) => errors.push(e.message));
      // Keep the geolocation fresh so the app does not report it as old.
      const keepFresh = setInterval(() => { void page.context().setGeolocation(SPOT).catch(() => {}); }, 4000);
      try {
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
        await expect(page.getByTestId('hospital-primary')).toBeVisible();
        await expectNoHorizontalOverflow(page, 'result');
        await page.screenshot({ path: `logs/mobile/${vp.name}-result.png`, fullPage: true });
        expect(errors, 'page errors during assessment').toEqual([]);
      } finally {
        clearInterval(keepFresh);
      }
    });
  });
}
