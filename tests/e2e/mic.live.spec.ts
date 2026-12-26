// Microphone path with a fake capture device that plays a recorded Tamil sample (no real mic needed).
// Real chain: getUserMedia -> PCM segments -> /v2/intake/transcribe (Sarvam STT) -> /v2/intake/turn (Claude).
// Speech replies are blocked here so the test spends no Vakyam credits; playback is covered by audio.live.spec.ts.
import { test, expect } from '@playwright/test';
import { existsSync } from 'node:fs';
import { join } from 'node:path';

// The recorded sample is not in the repository. Point VOICE_SAMPLE_DIR at a folder that contains Anand_ta-IN.wav.
// Without it the test is skipped rather than failing on a missing file.
const SAMPLE_DIR = process.env.VOICE_SAMPLE_DIR;
const SAMPLE_WAV = SAMPLE_DIR ? join(SAMPLE_DIR, 'Anand_ta-IN.wav') : undefined;
const HAS_SAMPLE = !!SAMPLE_WAV && existsSync(SAMPLE_WAV);
// Chromium takes the capture file as a forward-slash path.
const SAMPLE_ARG = HAS_SAMPLE ? `--use-file-for-fake-audio-capture=${SAMPLE_WAV!.replace(/\\/g, '/')}` : undefined;

test.use({
  permissions: ['microphone'],
  launchOptions: {
    args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', ...(SAMPLE_ARG ? [SAMPLE_ARG] : [])],
  },
});

test('Tamil speech from the microphone is transcribed and answered', async ({ page }) => {
  test.skip(!HAS_SAMPLE, 'Set VOICE_SAMPLE_DIR to a folder that contains Anand_ta-IN.wav to run this test.');
  test.setTimeout(120_000);
  const transcribeStatus: number[] = [];
  const turnStatus: number[] = [];
  await page.route(/\/v2\/intake\/speak(-stream)?$/, (route) => route.abort());
  const transcripts: string[] = [];
  page.on('response', async (r) => {
    if (r.url().includes('/v2/intake/transcribe')) { transcribeStatus.push(r.status()); transcripts.push((await r.text().catch(() => '')).slice(0, 300)); }
    if (r.url().includes('/v2/intake/turn')) turnStatus.push(r.status());
  });
  await page.goto('/');
  await page.getByRole('combobox', { name: 'Language' }).selectOption('ta');
  await page.getByTestId('start').click();
  await page.getByTestId('details-continue').click();
  await page.getByTestId('intake-mic').click();
  await page.waitForTimeout(9000);
  await page.getByTestId('intake-mic').click();
  await expect.poll(() => transcribeStatus.length, { timeout: 60_000 }).toBeGreaterThan(0);
  // The turn is sent only after the final transcript is assembled (after the mic stops and segments return).
  await expect.poll(() => turnStatus.length, { timeout: 90_000 }).toBeGreaterThan(0);
  const region = page.getByRole('region', { name: /Conversation|உரையாடல்/ });
  const heard = transcripts.join(' ').match(/"transcript":"([^"]+)"/)?.[1] ?? '';
  const firstWords = heard.split(' ').slice(0, 2).join(' ');
  await expect(region).toContainText(firstWords, { timeout: 30_000 });
  console.log('MIC transcribe statuses', JSON.stringify(transcribeStatus), 'turn statuses', JSON.stringify(turnStatus));
  console.log('MIC heard:', heard);
  console.log('MIC conversation:', (await region.innerText()).slice(0, 600));
  expect(transcribeStatus).toContain(200);
});
