// @vitest-environment jsdom
// Landing (Home) screen: hero asset, headline, start pill, Call 108 popup, hospital list labels.
import { existsSync, statSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { webcrypto, createHash } from 'node:crypto';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, cleanup, within } from '@testing-library/react';
import { App } from '../src/app/App';

const file = (rel: string) => readFileSync(new URL(rel, import.meta.url));
const FILES: Record<string, Buffer> = {
  '/packs/manifest.json': file('../public/packs/manifest.json'),
  '/packs/corridor-x.json': file('../public/packs/corridor-x.json'),
  '/exceptions.json': file('../public/exceptions.json'),
};

beforeEach(() => {
  vi.stubGlobal('crypto', {
    randomUUID: () => webcrypto.randomUUID(),
    getRandomValues: (a: Uint8Array) => webcrypto.getRandomValues(a),
    subtle: { digest: async (_alg: string, data: ArrayBuffer) => { const d = createHash('sha256').update(Buffer.from(data)).digest(); return d.buffer.slice(d.byteOffset, d.byteOffset + d.byteLength); } },
  });
  vi.stubGlobal('fetch', vi.fn(async (u: string) => { const b = FILES[new URL(u, 'http://l').pathname]; if (!b) throw new Error('404'); return new Response(b); }));
  window.localStorage.clear();
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe('landing hero asset', () => {
  it('exists under public/landing and is at most about 300 KB', () => {
    const p = join(dirname(fileURLToPath(import.meta.url)), '..', 'public', 'landing', 'landing-hero.webp');
    expect(existsSync(p)).toBe(true);
    expect(statSync(p).size).toBeLessThanOrEqual(300 * 1024);
  });
});

describe('landing screen', () => {
  it('shows the headline, the red start pill, Call 108 and Find Hospitals', async () => {
    render(<App />);
    await screen.findByTestId('start');
    expect(screen.getByText('Every second matters.')).toBeTruthy();
    expect(screen.getByTestId('start').className).toContain('gh-pill--red');
    expect(screen.getByTestId('landing-hero-image').getAttribute('src')).toMatch(/landing\/landing-hero\.webp$/);
    expect(screen.getByTestId('home-find-hospitals').textContent).toContain('Find Hospitals');
  });

  it('Call 108 on the landing screen opens the simulation popup, not a dialler', async () => {
    render(<App />);
    await screen.findByTestId('start');
    fireEvent.click(screen.getByTestId('home-call-108'));
    expect(screen.getByTestId('sim-text').textContent).toMatch(/^This is a simulation\. Calling 108 will connect to the real emergency service once Golden Hour is scalable and authorised\.$/);
    fireEvent.click(screen.getByTestId('sim-close'));
    expect(screen.queryByTestId('sim-dialog')).toBeNull();
  });

  it('Find Hospitals lists the demo hospitals with evidence labels and no live claims', async () => {
    render(<App />);
    await screen.findByTestId('start');
    fireEvent.click(screen.getByTestId('home-find-hospitals'));
    const list = await screen.findByTestId('hospitals-list');
    const rows = within(list).getAllByTestId('hospital-row');
    expect(rows.length).toBeGreaterThan(0);
    for (const r of rows) {
      expect(r.textContent).toMatch(/Documented in source|Unknown/);
      expect(r.textContent).toMatch(/Demo data/);
      expect(r.textContent).toMatch(/ETA unavailable/);
    }
    expect(list.textContent).not.toMatch(/\blive\b|on duty|available now/i);
  });
});
