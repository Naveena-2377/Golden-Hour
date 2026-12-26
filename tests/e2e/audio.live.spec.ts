// Real audio playback in the browser through the live API (Vakyam TTS, with Sarvam fallback if Vakyam fails).
// SPENDS VAKYAM CREDITS: opt-in only. Run with LIVE_TTS=1 (pnpm e2e:audio). Each test sends a few short replies.
import { test, expect, type Page } from '@playwright/test';

test.skip(!process.env.LIVE_TTS, 'costs Vakyam credits; set LIVE_TTS=1 to run');

async function hookAudio(page: Page) {
  await page.addInitScript(() => {
    const w = window as unknown as { __play: number; __buf: number };
    w.__play = 0; w.__buf = 0;
    const origStart = AudioBufferSourceNode.prototype.start;
    AudioBufferSourceNode.prototype.start = function (...args: unknown[]) { w.__buf++; return (origStart as (...a: unknown[]) => void).apply(this, args); };
    const origPlay = HTMLMediaElement.prototype.play;
    HTMLMediaElement.prototype.play = function () { w.__play++; return origPlay.call(this); };
  });
}

test.describe('website audio playback (live Vakyam)', () => {
  test.setTimeout(180_000);

  test('English: greeting and a typed reply are spoken through the browser audio output', async ({ page }) => {
    await hookAudio(page);
    const speech: { url: string; status: number; bytes: number; ms: number }[] = [];
    page.on('response', async (r) => {
      if (/\/v2\/intake\/speak/.test(r.url())) {
        const body = await r.body().catch(() => Buffer.alloc(0));
        speech.push({ url: r.url().replace(/^.*\/v2/, '/v2'), status: r.status(), bytes: body.length, ms: Date.now() });
      }
    });
    await page.goto('/');
    await page.getByTestId('start').click();
    await page.getByTestId('details-continue').click();
    await expect.poll(() => page.evaluate(() => (window as unknown as { __play: number; __buf: number }).__play + (window as unknown as { __play: number; __buf: number }).__buf), { timeout: 60_000 }).toBeGreaterThan(0);

    const sentAt = Date.now();
    await page.getByRole('textbox', { name: 'Or type here' }).fill('Two bikes collided. One person is hurt and not breathing normally.');
    await page.getByRole('button', { name: 'Send' }).click();
    await expect.poll(() => speech.some((s) => s.status === 200 && s.bytes > 1000), { timeout: 60_000 }).toBe(true);
    const ok = speech.filter((s) => s.status === 200 && s.bytes > 1000);
    const before = await page.evaluate(() => (window as unknown as { __buf: number }).__buf);
    await expect.poll(() => page.evaluate(() => (window as unknown as { __buf: number; __play: number }).__buf + (window as unknown as { __play: number }).__play), { timeout: 30_000 }).toBeGreaterThan(before);
    console.log('EN speech responses', JSON.stringify(ok.map((s) => ({ url: s.url, bytes: s.bytes, ms_after_send: s.ms - sentAt }))));
    console.log('EN playback counters', JSON.stringify(await page.evaluate(() => ({ buffers: (window as unknown as { __buf: number }).__buf, media: (window as unknown as { __play: number }).__play }))));
  });

  test('Tamil: a typed Tamil turn gets a Tamil spoken reply that plays', async ({ page }) => {
    await hookAudio(page);
    const speech: { status: number; bytes: number }[] = [];
    page.on('response', async (r) => {
      if (/\/v2\/intake\/speak/.test(r.url())) speech.push({ status: r.status(), bytes: (await r.body().catch(() => Buffer.alloc(0))).length });
    });
    await page.goto('/');
    await page.getByRole('combobox', { name: 'Language' }).selectOption('ta');
    await page.getByTestId('start').click();
    await page.getByTestId('details-continue').click();
    // Tamil UI label for the typed box (i18n intake.typeHere, Tamil).
    await page.getByRole('textbox', { name: 'அல்லது இங்கே தட்டச்சு செய்யுங்கள்' }).fill('ஒருவர் காயமடைந்துள்ளார்.');
    await page.getByRole('button', { name: 'அனுப்பு' }).click();
    await expect.poll(() => speech.some((s) => s.status === 200 && s.bytes > 1000), { timeout: 60_000 }).toBe(true);
    await expect.poll(() => page.evaluate(() => { const w = window as unknown as { __buf: number; __play: number }; return w.__buf + w.__play; }), { timeout: 30_000 }).toBeGreaterThan(0);
    console.log('TA speech responses', JSON.stringify(speech.filter((s) => s.status === 200)));
  });
});
