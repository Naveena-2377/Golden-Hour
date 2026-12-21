// @vitest-environment jsdom
// Regression: "change location" on the Details screen opened manual km entry, which rendered a blank page.
import { readFileSync } from 'node:fs';
import { webcrypto, createHash } from 'node:crypto';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, cleanup } from '@testing-library/react';
import { App } from '../src/app/App';

vi.mock('../src/nav/NavigationMap', () => ({ NavigationMap: () => null }));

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

describe('manual location from Details', () => {
  it('opens the km entry screen (not a blank page) and returns to Details on back', async () => {
    render(<App />);
    fireEvent.click(await screen.findByTestId('start'));
    fireEvent.click(await screen.findByTestId('location-change'));
    expect(await screen.findByTestId('km-input')).toBeTruthy();
    expect(document.querySelector('[data-screen="KM_ENTRY"]')).toBeTruthy();
    fireEvent.click(screen.getByTestId('back'));
    expect(await screen.findByTestId('details-title')).toBeTruthy();
  });
});
