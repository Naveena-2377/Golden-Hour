// @vitest-environment jsdom
// Integration: mounts the real <App/> and drives the demo flows with the bundled sample pack. (Playwright on a real phone is still required for flight mode.)
import { readFileSync } from 'node:fs';
import { webcrypto, createHash } from 'node:crypto';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, cleanup, within } from '@testing-library/react';
import { App } from '../src/app/App';

// Leaflet's SVG renderer does not run under jsdom. The map has its own tests (test/nav/NavigationMap.test.tsx); this file checks the flow.
vi.mock('../src/nav/NavigationMap', () => ({ NavigationMap: () => null }));

const file = (rel: string) => readFileSync(new URL(rel, import.meta.url));
const FILES: Record<string, Buffer> = {
  '/packs/manifest.json': file('../public/packs/manifest.json'),
  '/packs/corridor-x.json': file('../public/packs/corridor-x.json'),
  '/exceptions.json': file('../public/exceptions.json'),
};
// Simulated GPS fixes (demo pack only) at the real pack points P0420F (km 42) and P0800F (km 80).
const SIM_KM42 = '?lat=12.9566556&lon=79.9432471&acc=20';
const SIM_KM80 = '?lat=12.8741412&lon=79.6199557&acc=20';
const PACK = JSON.parse(file('../public/packs/corridor-x.json').toString('utf8')) as { corridor: { highway: string }; hospitals: Record<string, { source_date: string }> };
const click = (id: string) => fireEvent.click(screen.getByTestId(id));
// A fix at a km with both carriageways asks which side of the road (Result screen). The simulated fix has no heading, so the user picks.
const pickSideF = async () => { await screen.findByTestId('dir-ask'); click('side-F'); };
const has108 = () => { expect(screen.getByTestId('call-108').tagName).toBe('BUTTON'); expect(screen.getByTestId('call-112')).toBeTruthy(); expect(screen.getByTestId('demo-banner')).toBeTruthy(); expect(document.querySelector('a[href^="tel:"]')).toBeNull(); };
const setLang = (value: string) => fireEvent.change(screen.getByTestId('lang-select'), { target: { value } });

beforeEach(() => {
  // Node 20 + jsdom: webcrypto rejects ArrayBuffers from another realm, so hash with node:crypto (same SHA-256, realm-agnostic).
  vi.stubGlobal('crypto', {
    randomUUID: () => webcrypto.randomUUID(),
    getRandomValues: (a: Uint8Array) => webcrypto.getRandomValues(a),
    subtle: { digest: async (_alg: string, data: ArrayBuffer) => { const d = createHash('sha256').update(Buffer.from(data)).digest(); return d.buffer.slice(d.byteOffset, d.byteOffset + d.byteLength); } },
  });
  vi.stubGlobal('fetch', vi.fn(async (u: string) => { const b = FILES[new URL(u, 'http://l').pathname]; if (!b) throw new Error('404'); return new Response(b); }));
  window.localStorage.clear();
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.history.pushState({}, '', '/'); });

async function boot(search = '') { window.history.pushState({}, '', '/' + search); render(<App />); await screen.findByTestId('start'); }

describe('helper app, end to end (jsdom)', () => {
  it('loads from the bundled pack, shows safety text + DEMO banner + 108/112', async () => {
    await boot(); has108(); expect(screen.getByTestId('scene-safety')).toBeTruthy();
  });
  it('Red flow from a simulated GPS point: 1 hurt, awake, hip/thigh -> RED, nearest Level 1, verification + data date, handover card', async () => {
    await boot(SIM_KM42);
    click('start'); click('details-continue'); has108();
    click('answer-one'); has108();
    click('answer-yes'); has108();
    click('tile-T07'); click('q4-continue'); await pickSideF(); has108();
    await screen.findByTestId('urgency');
    expect(screen.getByTestId('urgency').getAttribute('data-colour')).toBe('red');
    await waitFor(() => expect(screen.getByTestId('hospital-primary').getAttribute('data-hospital')).toBe('H119'));
    const primary = screen.getByTestId('hospital-primary');
    expect(within(primary).getByTestId('verification').textContent).toMatch(/Not live-verified/);
    expect(within(primary).getByTestId('data-date').textContent).toContain(PACK.hospitals.H119.source_date);
    expect(within(primary).getByTestId('recommended-badge').textContent).toBe('Recommended');
    expect(screen.getByTestId('loc-main').textContent).toMatch(new RegExp(PACK.corridor.highway)); has108();
  });
  it('2+ hurt stops at Red after one question', async () => {
    await boot(SIM_KM42); click('start'); click('details-continue'); click('answer-two'); await pickSideF();
    await screen.findByTestId('urgency'); expect(screen.queryByTestId('question-title')).toBeNull();
  });
  it('not breathing shows "Tell 108 now"', async () => {
    await boot(SIM_KM42); click('start'); click('details-continue'); click('answer-one'); click('answer-no'); click('answer-unsure'); await pickSideF();
    await screen.findByTestId('tell-108');
  });
  it('Red at km 80 shows the nearest Level 1 as primary, with no automatic staged plan', async () => {
    // Engine rule (2026-12-19): the plan is the nearest Level 1 hospital. A sooner
    // Level 2/3 hospital is a protocol-gated option, never an automatic staged plan.
    await boot(SIM_KM80); click('start'); click('details-continue'); click('answer-two'); await pickSideF();
    await waitFor(() => expect(screen.getByTestId('hospital-primary').getAttribute('data-hospital')).toBe('H119'));
    expect(screen.queryByTestId('staged-plan')).toBeNull();
  });
  it('GPS denied -> kilometre entry -> result; bad km is refused, never guessed', async () => {
    vi.stubGlobal('navigator', { ...navigator, onLine: true, geolocation: { watchPosition: (_ok: unknown, err: (e: { code: number }) => void) => { setTimeout(() => err({ code: 1 }), 10); return 1; }, clearWatch: () => {} } });
    await boot(); click('start'); click('details-continue');
    await screen.findByTestId('loc-problem'); has108();
    click('answer-two');
    await screen.findByTestId('km-input'); expect(screen.getByTestId('gps-hint')).toBeTruthy(); has108();
    fireEvent.change(screen.getByTestId('km-input'), { target: { value: '108' } }); click('dir-F'); click('km-submit');
    expect(screen.getByTestId('km-error')).toBeTruthy();
    fireEvent.change(screen.getByTestId('km-input'), { target: { value: '42' } }); click('km-submit');
    await screen.findByTestId('urgency');
    await waitFor(() => expect(screen.getByTestId('hospital-primary').getAttribute('data-hospital')).toBe('H119'));
  });
  it('outside the corridor -> off-coverage screen, 108/112 kept, no hospital guessed', async () => {
    await boot('?lat=13.5&lon=80.5&acc=20'); click('start'); click('details-continue'); click('answer-two');
    await screen.findByTestId('offcoverage-title'); has108(); expect(screen.queryByTestId('hospital-primary')).toBeNull();
  });
  it('Tamil toggle mid-question keeps the answers and the screen', async () => {
    await boot(SIM_KM42); click('start'); click('details-continue'); click('answer-one');
    expect(screen.getByTestId('progress').textContent).toBe('Question 2');
    setLang('ta');
    expect(screen.getByTestId('progress').textContent).toBe('கேள்வி 2'); expect(document.documentElement.lang).toBe('ta'); has108();
    setLang('en'); expect(screen.getByTestId('progress').textContent).toBe('Question 2');
  });
  it('Back from a question clears the later answers and returns Home from Q1', async () => {
    await boot(); click('start'); click('details-continue'); click('answer-one'); click('back');
    expect(screen.getByTestId('progress').textContent).toBe('Question 1'); click('back'); await screen.findByTestId('details-title');
  });
});

describe('Way 2 precondition (jsdom)', () => {
  it('live navigation stays disabled until EMS advice is recorded and the destination is confirmed', async () => {
    await boot(SIM_KM42);
    click('start'); click('details-continue'); click('answer-one'); click('answer-yes'); click('tile-T07'); click('q4-continue'); await pickSideF();
    await screen.findByTestId('choose-way2'); click('choose-way2');
    const start = () => screen.getByTestId('way2-start') as HTMLButtonElement;
    expect(start().disabled).toBe(true);
    expect(screen.getByTestId('nav-block').textContent).toMatch(/Record EMS advice/);
    click('advice-ems_control'); click('advice-record');
    expect(start().disabled).toBe(true);
    expect(screen.getByTestId('nav-block').textContent).toMatch(/Confirm the destination/);
    click('dest-H119'); click('destination-confirm');
    expect(start().disabled).toBe(false);
    click('way2-start');
    await screen.findByTestId('nav-sheet'); has108();
  });
});

describe('Way 1, handover, close and tabs (jsdom)', () => {
  const toReferral = async () => {
    await boot(SIM_KM42);
    click('start'); click('details-continue'); click('answer-one'); click('answer-yes'); click('tile-T07'); click('q4-continue'); await pickSideF();
    await screen.findByTestId('choose-way1');
  };

  it('Way 1 labels ambulance status as user-reported, never EMS-confirmed, and offers a share that sends nothing', async () => {
    await toReferral(); click('choose-way1');
    click('amb-on_the_way');
    expect(screen.getByTestId('amb-recorded').textContent).toMatch(/user-reported, not EMS-confirmed/);
    expect(screen.queryByTestId('mock-label')).toBeNull();
    expect(screen.getByTestId('share-card').textContent).toMatch(/Nothing is sent to any hospital or system/);
    has108();
  });

  it('Share handover falls back to a selectable text box with no coordinates and no patient name', async () => {
    await toReferral(); click('choose-way1');
    Object.defineProperty(navigator, 'share', { value: undefined, configurable: true });
    Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true });
    click('way1-share');
    const box = screen.getByTestId('way1-share-text') as HTMLTextAreaElement;
    expect(box.value).toMatch(/Golden Hour handover/);
    expect(box.value).toMatch(/Destination:/);
    expect(box.value).not.toMatch(/\d{1,2}\.\d{3,}/);
  });

  it('handover shows three views from one record; unknowns are shown as unknown', async () => {
    await toReferral(); click('choose-way1'); click('open-handover');
    expect(screen.getByTestId('h-count').textContent).toBe('1 person');
    click('ho-tab-driver');
    expect(screen.getByTestId('ho-driver').textContent).toMatch(/Entrance or gate: Not recorded/);
    expect(screen.queryByText(/Destination entrance: Unknown/)).toBeNull();
    click('ho-tab-clinician');
    const uncertain = screen.getByTestId('h-uncertain').textContent ?? '';
    expect(uncertain).toMatch(/Able to walk: Unknown/);
    has108();
  });

  it('closing needs a reason; the closed record keeps the reason', async () => {
    await toReferral(); click('choose-way1'); click('open-handover'); click('ho-close');
    expect((screen.getByTestId('close-submit') as HTMLButtonElement).disabled).toBe(true);
    click('close-close.r1');
    click('close-submit');
    expect(screen.getByTestId('closed-title').textContent).toBe('Incident closed');
    expect(screen.getByTestId('closed-reason').textContent).toMatch(/Handed over to the receiving team/);
    has108();
  });

  it('the bottom nav has four items and switches tabs; Call 108 stays visible on each tab', async () => {
    await boot();
    const nav = screen.getByTestId('bottom-nav');
    expect(nav.querySelectorAll('[role="listitem"]').length).toBe(4);
    expect(screen.getByTestId('nav-home').getAttribute('aria-current')).toBe('page');
    has108();
    click('nav-map'); await screen.findByTestId('hospitals-list'); has108();
    expect(screen.getByTestId('nav-map').getAttribute('aria-current')).toBe('page');
    click('nav-report'); await screen.findByTestId('report-title'); has108();
    click('nav-profile'); await screen.findByTestId('profile-title'); has108();
    expect(screen.getByTestId('profile-title').textContent).toBe('Profile');
    click('nav-home'); await screen.findByTestId('start'); has108();
  });
});

describe('live navigation report action (jsdom)', () => {
  it('Report on the navigation sheet opens the handover', async () => {
    await boot(SIM_KM42);
    click('start'); click('details-continue'); click('answer-one'); click('answer-yes'); click('tile-T07'); click('q4-continue'); await pickSideF();
    await screen.findByTestId('choose-way2'); click('choose-way2');
    click('advice-ems_control'); click('advice-record'); click('dest-H119'); click('destination-confirm'); click('way2-start');
    await screen.findByTestId('nav-sheet');
    if (screen.getByTestId('nav-sheet').getAttribute('data-snap') !== 'expanded') fireEvent.click(screen.getByTestId('sheet-grab'));   // sheet starts expanded; actions show there
    fireEvent.click(screen.getByRole('button', { name: 'Report' }));
    await screen.findByTestId('ho-title');
    has108();
  });
});
