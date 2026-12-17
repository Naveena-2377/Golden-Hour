import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { select } from '../src/select';
import { snapToPoint } from '../src/snap';

const pack = JSON.parse(
  readFileSync(new URL('../../../contracts/fixtures/pack.sample.json', import.meta.url), 'utf8'),
);

function percentile(values: number[], fraction: number): number {
  const ordered = [...values].sort((a, b) => a - b);
  const index = Math.min(ordered.length - 1, Math.max(0, Math.ceil(fraction * ordered.length) - 1));
  return ordered[index];
}

function withNetworkDisabled<T>(run: () => T): T {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (() => {
    throw new Error('network disabled');
  }) as typeof fetch;
  try {
    return run();
  } finally {
    globalThis.fetch = originalFetch;
  }
}

describe('offline decision surface', () => {
  it('selects and snaps deterministically without network access', () => {
    withNetworkDisabled(() => {
      const point = pack.points[0];
      const input = {
        colour: 'red' as const,
        point,
        pack,
        exceptions: [],
        now: '2026-12-16T10:00:00Z',
        period: 'day' as const,
      };
      const first = select(input);
      const second = select({ ...input });
      expect(second).toEqual(first);
      expect(first.plan.length).toBeGreaterThan(0);

      const snapped = snapToPoint(
        pack,
        { lat: point.lat, lon: point.lon, accuracy_m: 10 },
        0,
      );
      expect(snapped.status).toBe('fixed');
      expect(snapped.point?.id).toBe(point.id);
    });
  });

  it('keeps host decision latency well under the 100 ms target', () => {
    const points = pack.points;
    const colours = ['red', 'yellow', 'green'] as const;
    const periods = ['day', 'night'] as const;
    const samplesMs: number[] = [];
    const iterations = 1000;
    for (let index = 0; index < iterations; index += 1) {
      const colour = colours[index % colours.length];
      const period = periods[index % periods.length];
      const point = points[index % points.length];
      const started = performance.now();
      select({ colour, point, pack, exceptions: [], now: '2026-12-16T10:00:00Z', period });
      samplesMs.push(performance.now() - started);
    }
    expect(percentile(samplesMs, 0.5)).toBeLessThan(100);
    expect(percentile(samplesMs, 0.95)).toBeLessThan(100);
  });

  it('keeps snapping latency well under the 100 ms target', () => {
    const point = pack.points[0];
    const samplesMs: number[] = [];
    for (let index = 0; index < 200; index += 1) {
      const started = performance.now();
      const snapped = snapToPoint(
        pack,
        { lat: point.lat, lon: point.lon, accuracy_m: 10 },
        0,
      );
      samplesMs.push(performance.now() - started);
      expect(snapped.status).toBe('fixed');
    }
    expect(percentile(samplesMs, 0.95)).toBeLessThan(100);
  });
});
