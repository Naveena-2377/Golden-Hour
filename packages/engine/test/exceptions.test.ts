import { describe, expect, it, vi } from 'vitest';
import type { ApiException, Capability, Cand } from '../src/types';
import { SelectionInputError } from '../src/errors';
import { splitByException } from '../src/exceptions';

const NOW = '2026-12-16T10:00:00Z';
const CANDIDATES: Cand[] = [
  ['H003', 300, 3500],
  ['H002', 480, 6000],
  ['H001', 1320, 18400],
  ['H004', 1800, 26000],
];
const RED_REQUIRED: Capability[] = ['emergency', 'surgery', 'ct', 'blood'];
const YELLOW_REQUIRED: Capability[] = ['emergency'];

function exception(
  hospitalId: string,
  capability: Capability = 'emergency',
  fromTs = '2026-12-16T00:00:00Z',
  untilTs = '2026-12-17T00:00:00Z',
  id = 1,
): ApiException {
  return { id, hospital_id: hospitalId, capability, from_ts: fromTs, until_ts: untilTs };
}

describe('hospital capability exception engine', () => {
  it('skips an active relevant exception and preserves skipped shape', () => {
    const candidates = structuredClone(CANDIDATES);
    const result = splitByException(
      candidates,
      RED_REQUIRED,
      [exception('H002', 'ct')],
      NOW,
    );
    expect(result.ok).toEqual([candidates[0], candidates[2], candidates[3]]);
    expect(result.skipped).toEqual([
      { hospital_id: 'H002', capability: 'ct', until_ts: '2026-12-17T00:00:00Z' },
    ]);
  });

  it('is active exactly at from_ts and inactive exactly at until_ts', () => {
    const fromException = exception(
      'H002',
      'ct',
      '2026-12-16T10:00:00Z',
      '2026-12-16T11:00:00Z',
    );
    expect(
      splitByException(CANDIDATES, RED_REQUIRED, [fromException], NOW).skipped,
    ).toHaveLength(1);

    const untilException = exception(
      'H002',
      'ct',
      '2026-12-16T09:00:00Z',
      '2026-12-16T10:00:00Z',
    );
    expect(
      splitByException(CANDIDATES, RED_REQUIRED, [untilException], NOW).skipped,
    ).toEqual([]);
  });

  it('ignores future and expired exceptions', () => {
    const future = exception(
      'H002',
      'ct',
      '2026-12-16T10:00:01Z',
      '2026-12-16T11:00:00Z',
    );
    const expired = exception(
      'H002',
      'ct',
      '2026-12-16T08:00:00Z',
      '2026-12-16T09:59:59Z',
    );
    expect(splitByException(CANDIDATES, RED_REQUIRED, [future], NOW).skipped).toEqual([]);
    expect(splitByException(CANDIDATES, RED_REQUIRED, [expired], NOW).skipped).toEqual([]);
  });

  it('ignores an exception for a capability not required by the category', () => {
    const result = splitByException(
      CANDIDATES,
      YELLOW_REQUIRED,
      [exception('H002', 'ct')],
      NOW,
    );
    expect(result.ok).toEqual(CANDIDATES);
    expect(result.skipped).toEqual([]);
  });

  it('handles multiple exceptions for one hospital', () => {
    // First matching record is future; the later active relevant record applies.
    const skippedLater = splitByException(
      CANDIDATES,
      RED_REQUIRED,
      [
        exception('H002', 'emergency', '2026-12-16T12:00:00Z', '2026-12-16T13:00:00Z', 1),
        exception('H002', 'ct', '2026-12-16T00:00:00Z', '2026-12-17T00:00:00Z', 2),
      ],
      NOW,
    );
    expect(skippedLater.skipped).toEqual([
      { hospital_id: 'H002', capability: 'ct', until_ts: '2026-12-17T00:00:00Z' },
    ]);

    // An active irrelevant capability does not hide a later relevant exception.
    const skippedRelevant = splitByException(
      CANDIDATES,
      YELLOW_REQUIRED,
      [
        exception('H002', 'ct', '2026-12-16T00:00:00Z', '2026-12-16T11:00:00Z', 1),
        exception('H002', 'emergency', '2026-12-16T00:00:00Z', '2026-12-16T12:00:00Z', 2),
      ],
      NOW,
    );
    expect(skippedRelevant.skipped).toEqual([
      { hospital_id: 'H002', capability: 'emergency', until_ts: '2026-12-16T12:00:00Z' },
    ]);
  });

  it('uses the first active relevant exception when several are active', () => {
    const result = splitByException(
      CANDIDATES,
      RED_REQUIRED,
      [
        exception('H002', 'ct', '2026-12-16T00:00:00Z', '2026-12-16T11:00:00Z', 1),
        exception('H002', 'surgery', '2026-12-16T00:00:00Z', '2026-12-16T12:00:00Z', 2),
      ],
      NOW,
    );
    expect(result.skipped).toEqual([
      { hospital_id: 'H002', capability: 'ct', until_ts: '2026-12-16T11:00:00Z' },
    ]);
  });

  it('ignores an exception referencing an unknown hospital', () => {
    const baseline = splitByException(CANDIDATES, RED_REQUIRED, [], NOW);
    const result = splitByException(
      CANDIDATES,
      RED_REQUIRED,
      [exception('H999', 'emergency')],
      NOW,
    );
    expect(result).toEqual(baseline);
    expect(result.skipped).toEqual([]);
  });

  it('handles duplicate exception records once, with the first record winning', () => {
    const first = exception(
      'H002',
      'ct',
      '2026-12-16T00:00:00Z',
      '2026-12-16T11:00:00Z',
      1,
    );
    const duplicate = exception(
      'H002',
      'ct',
      '2026-12-16T00:00:00Z',
      '2026-12-16T12:00:00Z',
      1,
    );
    const result = splitByException(CANDIDATES, RED_REQUIRED, [first, duplicate], NOW);
    expect(result.skipped).toEqual([
      { hospital_id: 'H002', capability: 'ct', until_ts: '2026-12-16T11:00:00Z' },
    ]);
  });

  it('returns an empty ok list and all skipped hospitals when every candidate is excluded', () => {
    const exceptions = ['H003', 'H002', 'H001', 'H004'].map((hospitalId, index) =>
      exception(hospitalId, 'emergency', '2026-12-16T00:00:00Z', '2026-12-17T00:00:00Z', index + 1),
    );
    const result = splitByException(CANDIDATES, YELLOW_REQUIRED, exceptions, NOW);
    expect(result.ok).toEqual([]);
    expect(result.skipped).toEqual(
      ['H003', 'H002', 'H001', 'H004'].map((hospitalId) => ({
        hospital_id: hospitalId,
        capability: 'emergency',
        until_ts: '2026-12-17T00:00:00Z',
      })),
    );
  });

  it('treats empty/unavailable exception data as no exclusions without inventing availability', () => {
    const result = splitByException(CANDIDATES, RED_REQUIRED, [], NOW);
    expect(result.ok).toEqual(CANDIDATES);
    expect(result.skipped).toEqual([]);
  });

  it('ignores stale cached exception data that has expired', () => {
    const stale = exception(
      'H002',
      'ct',
      '2026-12-10T00:00:00Z',
      '2026-12-11T00:00:00Z',
    );
    expect(splitByException(CANDIDATES, RED_REQUIRED, [stale], NOW).skipped).toEqual([]);
  });

  it('uses the supplied now argument rather than the device clock', () => {
    vi.useFakeTimers();
    try {
      vi.setSystemTime(new Date('2030-01-01T00:00:00Z'));
      const current = exception(
        'H002',
        'ct',
        '2026-12-16T00:00:00Z',
        '2026-12-17T00:00:00Z',
      );
      expect(
        splitByException(CANDIDATES, RED_REQUIRED, [current], NOW).skipped,
      ).toHaveLength(1);
      expect(
        splitByException(CANDIDATES, RED_REQUIRED, [current], '2030-01-01T00:00:00Z').skipped,
      ).toEqual([]);
    } finally {
      vi.useRealTimers();
    }
  });

  it('compares equivalent timezone representations consistently and preserves until_ts', () => {
    const offsetException = exception(
      'H002',
      'ct',
      '2026-12-16T15:30:00+05:30', // 10:00Z
      '2026-12-16T16:30:00+05:30', // 11:00Z
    );
    for (const now of [
      '2026-12-16T10:00:00Z',
      '2026-12-16T15:30:00+05:30',
      '2026-12-16T10:59:59Z',
    ]) {
      expect(
        splitByException(CANDIDATES, RED_REQUIRED, [offsetException], now).skipped,
      ).toEqual([
        {
          hospital_id: 'H002',
          capability: 'ct',
          until_ts: '2026-12-16T16:30:00+05:30',
        },
      ]);
    }
    for (const now of ['2026-12-16T11:00:00Z', '2026-12-16T15:29:59+05:30']) {
      expect(
        splitByException(CANDIDATES, RED_REQUIRED, [offsetException], now).skipped,
      ).toEqual([]);
    }
  });

  it('does not mutate the candidate or exception inputs', () => {
    const candidates = structuredClone(CANDIDATES);
    const exceptions = [
      exception('H002', 'ct', '2026-12-16T00:00:00Z', '2026-12-17T00:00:00Z'),
      exception('H003', 'emergency', '2026-12-16T00:00:00Z', '2026-12-17T00:00:00Z', 2),
    ];
    const candidatesBefore = structuredClone(candidates);
    const exceptionsBefore = structuredClone(exceptions);
    splitByException(candidates, RED_REQUIRED, exceptions, NOW);
    expect(candidates).toEqual(candidatesBefore);
    expect(exceptions).toEqual(exceptionsBefore);
  });

  it.each([
    {
      label: 'malformed from_ts',
      value: {
        hospital_id: 'H002',
        capability: 'ct',
        from_ts: 'not-a-timestamp',
        until_ts: '2026-12-17T00:00:00Z',
      },
    },
    {
      label: 'malformed until_ts',
      value: {
        hospital_id: 'H002',
        capability: 'ct',
        from_ts: '2026-12-16T00:00:00Z',
        until_ts: 'not-a-timestamp',
      },
    },
    {
      label: 'inverted interval',
      value: {
        hospital_id: 'H002',
        capability: 'ct',
        from_ts: '2026-12-17T00:00:00Z',
        until_ts: '2026-12-16T00:00:00Z',
      },
    },
    {
      label: 'empty interval',
      value: {
        hospital_id: 'H002',
        capability: 'ct',
        from_ts: '2026-12-16T00:00:00Z',
        until_ts: '2026-12-16T00:00:00Z',
      },
    },
    {
      label: 'missing until_ts',
      value: { hospital_id: 'H002', capability: 'ct', from_ts: '2026-12-16T00:00:00Z' },
    },
    {
      label: 'missing hospital_id',
      value: {
        capability: 'ct',
        from_ts: '2026-12-16T00:00:00Z',
        until_ts: '2026-12-17T00:00:00Z',
      },
    },
    {
      label: 'missing capability',
      value: {
        hospital_id: 'H002',
        from_ts: '2026-12-16T00:00:00Z',
        until_ts: '2026-12-17T00:00:00Z',
      },
    },
  ])('rejects malformed exception ($label)', ({ value }) => {
    expect(() =>
      splitByException(CANDIDATES, RED_REQUIRED, [value as ApiException], NOW),
    ).toThrow(SelectionInputError);
  });

  it.each([null, undefined, 'bad', {}, 42])(
    'rejects non-array exception input %s',
    (exceptions) => {
      expect(() =>
        splitByException(CANDIDATES, RED_REQUIRED, exceptions as any, NOW),
      ).toThrow(SelectionInputError);
    },
  );

  it('rejects a malformed now timestamp', () => {
    expect(() =>
      splitByException(CANDIDATES, RED_REQUIRED, [], 'not-a-timestamp'),
    ).toThrow(SelectionInputError);
  });
});
