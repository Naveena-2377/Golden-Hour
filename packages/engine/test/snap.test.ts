import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { currentPeriod, haversine, snapToPoint } from '../src/snap';
import { SelectionInputError } from '../src/errors';

const fixture: any = JSON.parse(
  readFileSync(new URL('../../../contracts/fixtures/pack.sample.json', import.meta.url), 'utf8'),
);

const LAT0 = 12;
const LON0 = 80;
// ~1 km per 0.009 degrees of latitude; tests only need a simple straight corridor.
const DEG_PER_KM = 0.009;

function cloneFixture(): any {
  return structuredClone(fixture);
}

interface PointOptions {
  id?: string;
  lat?: number;
  lon?: number;
}

function makePoint(km: number, dir: 'F' | 'R', options: PointOptions = {}): any {
  return {
    id: options.id ?? `P${String(Math.round(km * 10)).padStart(4, '0')}${dir}`,
    km,
    dir,
    lat: options.lat ?? LAT0 + km * DEG_PER_KM,
    lon: options.lon ?? LON0,
    cands: [],
  };
}

function packWith(
  points: any[],
  options: { off_corridor_m?: number; gps_max_error_m?: number } = {},
): any {
  const pack = cloneFixture();
  pack.points = points;
  if (options.off_corridor_m !== undefined) {
    pack.rules.thresholds.off_corridor_m = options.off_corridor_m;
  }
  if (options.gps_max_error_m !== undefined) {
    pack.rules.thresholds.gps_max_error_m = options.gps_max_error_m;
  }
  return pack;
}

function straightPoints(
  kms: number[],
  dirs: Array<'F' | 'R'> = ['F', 'R'],
): any[] {
  const points: any[] = [];
  for (const km of kms) {
    for (const dir of dirs) points.push(makePoint(km, dir));
  }
  return points;
}

function atKm(km: number, accuracy_m = 10): { lat: number; lon: number; accuracy_m: number } {
  return { lat: LAT0 + km * DEG_PER_KM, lon: LON0, accuracy_m };
}

function dateAt(hours: number, minutes: number, seconds = 0): Date {
  return new Date(2026, 0, 15, hours, minutes, seconds);
}

function packWithNight(from: unknown, to: unknown): any {
  const pack = cloneFixture();
  pack.speed.night_from = from;
  pack.speed.night_to = to;
  return pack;
}

describe('haversine', () => {
  it('returns zero for identical coordinates', () => {
    expect(haversine(12, 80, 12, 80)).toBe(0);
  });

  it('is symmetric', () => {
    expect(haversine(12, 80, 13, 81)).toBeCloseTo(haversine(13, 81, 12, 80), 6);
  });

  it('matches one degree of latitude on the reference sphere', () => {
    expect(haversine(12, 80, 13, 80)).toBeCloseTo(111194.93, 1);
  });

  it('matches one degree of longitude at the equator', () => {
    expect(haversine(0, 0, 0, 1)).toBeCloseTo(111194.93, 1);
  });

  it('stays finite for antipodal points', () => {
    expect(Number.isFinite(haversine(0, 0, 0, 180))).toBe(true);
  });
});

describe('snapToPoint location handling', () => {
  it('fixes a position exactly on a demand point', () => {
    const pack = packWith([makePoint(42, 'F')]);
    const result = snapToPoint(pack, atKm(42));
    expect(result.status).toBe('fixed');
    expect(result.point?.id).toBe('P0420F');
    expect(result.distance_m).toBe(0);
    expect(result.ambiguous_direction).toBeUndefined();
  });

  it('selects the nearest of two demand points when between them', () => {
    const pack = packWith([makePoint(42, 'F'), makePoint(43, 'F')]);
    const result = snapToPoint(pack, atKm(42.4));
    expect(result.status).toBe('fixed');
    expect(result.point?.km).toBe(42);
    expect(result.point?.dir).toBe('F');
    expect(result.ambiguous_direction).toBeUndefined();
  });

  it('returns off_coverage with a distance beyond the corridor threshold', () => {
    const pack = packWith([makePoint(42, 'F', { lat: 12, lon: 80 })]);
    const result = snapToPoint(pack, { lat: 12.02, lon: 80, accuracy_m: 10 });
    expect(result.status).toBe('off_coverage');
    expect(result.distance_m).toBeGreaterThan(1000);
  });

  it('accepts a distance exactly at the off-corridor threshold', () => {
    const point = makePoint(42, 'F', { lat: 12, lon: 80 });
    const user = { lat: 12.009, lon: 80, accuracy_m: 10 };
    const distance = haversine(user.lat, user.lon, point.lat, point.lon);
    const pack = packWith([point], { off_corridor_m: distance });
    const result = snapToPoint(pack, user);
    expect(result.status).toBe('fixed');
    expect(result.distance_m).toBeCloseTo(distance, 6);
  });

  it('rejects a distance just beyond the off-corridor threshold', () => {
    const point = makePoint(42, 'F', { lat: 12, lon: 80 });
    const user = { lat: 12.009, lon: 80, accuracy_m: 10 };
    const distance = haversine(user.lat, user.lon, point.lat, point.lon);
    const pack = packWith([point], { off_corridor_m: distance - 0.001 });
    const result = snapToPoint(pack, user);
    expect(result.status).toBe('off_coverage');
    expect(result.distance_m).toBeCloseTo(distance, 6);
  });

  it('returns off_coverage for an empty pack without Infinity', () => {
    const result = snapToPoint(packWith([]), atKm(42));
    expect(result).toEqual({ status: 'off_coverage' });
    expect(result.distance_m).toBeUndefined();
  });

  it('accepts GPS accuracy exactly at the configured maximum', () => {
    const pack = packWith([makePoint(42, 'F')], { gps_max_error_m: 500 });
    const result = snapToPoint(pack, atKm(42, 500));
    expect(result.status).toBe('fixed');
    expect(result.point?.id).toBe('P0420F');
  });

  it('asks for manual entry when GPS accuracy exceeds the configured maximum', () => {
    const pack = packWith([makePoint(42, 'F')], { gps_max_error_m: 500 });
    expect(snapToPoint(pack, atKm(42, 500.0001))).toEqual({ status: 'need_manual' });
  });

  it('handles a position on a parallel service road inside the corridor', () => {
    const pack = packWith(straightPoints([42, 43]));
    const result = snapToPoint(pack, { lat: atKm(42).lat, lon: LON0 + 0.0005, accuracy_m: 10 });
    expect(result.status).toBe('fixed');
    expect(result.ambiguous_direction).toBe(true);
  });

  it('is deterministic for equally near demand points', () => {
    const pack = packWith([makePoint(42, 'R'), makePoint(42, 'F')]);
    const first = snapToPoint(pack, atKm(42));
    const second = snapToPoint(pack, atKm(42));
    expect(second).toEqual(first);
    expect(first.point?.id).toBe('P0420F');
    expect(first.ambiguous_direction).toBe(true);
  });

  it('does not mutate the pack or the position', () => {
    const pack = packWith(straightPoints([42, 43]));
    const packBefore = structuredClone(pack);
    const position = atKm(42);
    const positionBefore = { ...position };
    snapToPoint(pack, position, 0);
    expect(pack).toEqual(packBefore);
    expect(position).toEqual(positionBefore);
  });
});

describe('snapToPoint direction handling', () => {
  it('chooses F when heading follows increasing km', () => {
    const pack = packWith(straightPoints([42, 43, 44]));
    const result = snapToPoint(pack, atKm(42), 0);
    expect(result.status).toBe('fixed');
    expect(result.point?.dir).toBe('F');
    expect(result.point?.km).toBe(42);
    expect(result.ambiguous_direction).toBeUndefined();
  });

  it('chooses R when heading follows decreasing km', () => {
    const pack = packWith(straightPoints([42, 43, 44]));
    const result = snapToPoint(pack, atKm(42), 180);
    expect(result.status).toBe('fixed');
    expect(result.point?.dir).toBe('R');
    expect(result.point?.km).toBe(42);
    expect(result.ambiguous_direction).toBeUndefined();
  });

  it.each([0, 10, 350, 359, 360, 60])('treats heading %s as forward', (heading) => {
    const pack = packWith(straightPoints([42, 43]));
    const result = snapToPoint(pack, atKm(42), heading);
    expect(result.point?.dir).toBe('F');
    expect(result.ambiguous_direction).toBeUndefined();
  });

  it.each([120, 170, 180, 190, 240])('treats heading %s as reverse', (heading) => {
    const pack = packWith(straightPoints([42, 43]));
    const result = snapToPoint(pack, atKm(42), heading);
    expect(result.point?.dir).toBe('R');
    expect(result.ambiguous_direction).toBeUndefined();
  });

  it.each([61, 90, 119, 270])(
    'does not guess a direction for weak/perpendicular heading %s',
    (heading) => {
      const pack = packWith(straightPoints([42, 43]));
      const result = snapToPoint(pack, atKm(42), heading);
      expect(result.status).toBe('fixed');
      expect(result.ambiguous_direction).toBe(true);
    },
  );

  it('normalises headings outside [0, 360)', () => {
    const pack = packWith(straightPoints([42, 43]));
    expect(snapToPoint(pack, atKm(42), 540).point?.dir).toBe('R'); // 180
    expect(snapToPoint(pack, atKm(42), -180).point?.dir).toBe('R');
    expect(snapToPoint(pack, atKm(42), -10).point?.dir).toBe('F'); // 350
  });

  it('uses increasing km as forward even when the corridor runs south', () => {
    const points = [
      makePoint(42, 'F', { lat: 12.018, lon: 80 }),
      makePoint(43, 'F', { lat: 12.009, lon: 80 }),
      makePoint(42, 'R', { lat: 12.018, lon: 80 }),
      makePoint(43, 'R', { lat: 12.009, lon: 80 }),
    ];
    const pack = packWith(points);
    const user = { lat: 12.018, lon: 80, accuracy_m: 10 };
    expect(snapToPoint(pack, user, 180).point?.dir).toBe('F');
    expect(snapToPoint(pack, user, 0).point?.dir).toBe('R');
  });

  it('chooses the nearest point of the selected direction', () => {
    const pack = packWith([
      makePoint(42, 'F'),
      makePoint(43, 'F'),
      makePoint(42, 'R'),
    ]);
    const user = atKm(42.4);
    expect(snapToPoint(pack, user, 0).point?.km).toBe(42);
    expect(snapToPoint(pack, user, 180).point?.km).toBe(42);
  });

  it('asks for manual entry when the selected direction has no point', () => {
    const onlyReverse = packWith(straightPoints([42, 43], ['R']));
    expect(snapToPoint(onlyReverse, atKm(42), 0)).toEqual({ status: 'need_manual' });

    const onlyForward = packWith(straightPoints([42, 43], ['F']));
    expect(snapToPoint(onlyForward, atKm(42), 180)).toEqual({ status: 'need_manual' });
  });

  it('does not pretend a distant opposite-direction point fits', () => {
    const pack = packWith([makePoint(42, 'F'), makePoint(100, 'R')]);
    expect(snapToPoint(pack, atKm(42), 180)).toEqual({ status: 'need_manual' });
  });

  it('flags ambiguity when both directions exist at the nearest km and heading is absent', () => {
    const pack = packWith([makePoint(42, 'F'), makePoint(42, 'R')]);
    const result = snapToPoint(pack, atKm(42), null);
    expect(result.status).toBe('fixed');
    expect(result.ambiguous_direction).toBe(true);
    expect(result.point?.dir).toBe('F');
  });

  it('flags ambiguity when heading is missing entirely', () => {
    const pack = packWith([makePoint(42, 'F'), makePoint(42, 'R')]);
    expect(snapToPoint(pack, atKm(42)).ambiguous_direction).toBe(true);
  });

  it('does not flag ambiguity when only one direction exists at the nearest km', () => {
    const pack = packWith([makePoint(42, 'F')]);
    const result = snapToPoint(pack, atKm(42));
    expect(result.status).toBe('fixed');
    expect(result.point?.dir).toBe('F');
    expect(result.ambiguous_direction).toBeUndefined();
  });

  it('does not flag ambiguity for a counterpart at a different km', () => {
    const pack = packWith([makePoint(42, 'F'), makePoint(43, 'R')]);
    const result = snapToPoint(pack, atKm(42));
    expect(result.status).toBe('fixed');
    expect(result.point?.dir).toBe('F');
    expect(result.ambiguous_direction).toBeUndefined();
  });

  it('handles a missing F/R counterpart without crashing', () => {
    const pack = packWith([makePoint(42, 'F'), makePoint(80, 'R')]);
    const result = snapToPoint(pack, atKm(42));
    expect(result.status).toBe('fixed');
    expect(result.point?.id).toBe('P0420F');
  });

  it('does not infer carriageway from a tiny lateral distance', () => {
    const forward = makePoint(42, 'F', { lat: atKm(42).lat, lon: LON0 });
    const reverse = makePoint(42, 'R', { lat: atKm(42).lat, lon: LON0 + 0.0000001 });
    const pack = packWith([forward, reverse]);
    const first = snapToPoint(pack, atKm(42));
    const second = snapToPoint(pack, atKm(42));
    expect(first.ambiguous_direction).toBe(true);
    expect(second).toEqual(first);
  });

  it('derives a local tangent on a curved corridor', () => {
    const points = [
      makePoint(40, 'F', { lat: 12.0, lon: 80.0 }),
      makePoint(41, 'F', { lat: 12.009, lon: 80.0 }),
      makePoint(42, 'F', { lat: 12.018, lon: 80.009 }),
      makePoint(40, 'R', { lat: 12.0, lon: 80.0 }),
      makePoint(41, 'R', { lat: 12.009, lon: 80.0 }),
      makePoint(42, 'R', { lat: 12.018, lon: 80.009 }),
    ];
    const pack = packWith(points);
    const user = { lat: 12.009, lon: 80.0, accuracy_m: 10 };
    expect(snapToPoint(pack, user, 27).point?.dir).toBe('F');
    expect(snapToPoint(pack, user, 207).point?.dir).toBe('R');
  });

  it('handles sparse points and corridor endpoints', () => {
    const pack = packWith([makePoint(42, 'F'), makePoint(80, 'F')]);
    expect(snapToPoint(pack, atKm(42), 0).point?.id).toBe('P0420F');
    expect(snapToPoint(pack, atKm(80), 0).point?.id).toBe('P0800F');
    expect(snapToPoint(pack, atKm(80), 180)).toEqual({ status: 'need_manual' });
  });

  it('resolves direction at both corridor endpoints when both directions exist', () => {
    const pack = packWith(straightPoints([42, 80]));
    for (const km of [42, 80]) {
      expect(snapToPoint(pack, atKm(km), 0).point?.dir).toBe('F');
      expect(snapToPoint(pack, atKm(km), 180).point?.dir).toBe('R');
    }
  });
});

describe('snapToPoint invalid input', () => {
  const validPack = () => packWith([makePoint(42, 'F')]);

  it.each([
    ['lat below -90', { lat: -90.1, lon: 80, accuracy_m: 10 }],
    ['lat above 90', { lat: 90.1, lon: 80, accuracy_m: 10 }],
    ['lat NaN', { lat: NaN, lon: 80, accuracy_m: 10 }],
    ['lat Infinity', { lat: Infinity, lon: 80, accuracy_m: 10 }],
    ['lat string', { lat: '12', lon: 80, accuracy_m: 10 }],
    ['lat null', { lat: null, lon: 80, accuracy_m: 10 }],
    ['lon below -180', { lat: 12, lon: -180.1, accuracy_m: 10 }],
    ['lon above 180', { lat: 12, lon: 180.1, accuracy_m: 10 }],
    ['lon NaN', { lat: 12, lon: NaN, accuracy_m: 10 }],
    ['lon Infinity', { lat: 12, lon: Infinity, accuracy_m: 10 }],
    ['lon string', { lat: 12, lon: '80', accuracy_m: 10 }],
    ['accuracy negative', { lat: 12, lon: 80, accuracy_m: -1 }],
    ['accuracy NaN', { lat: 12, lon: 80, accuracy_m: NaN }],
    ['accuracy Infinity', { lat: 12, lon: 80, accuracy_m: Infinity }],
    ['accuracy string', { lat: 12, lon: 80, accuracy_m: '10' }],
    ['accuracy null', { lat: 12, lon: 80, accuracy_m: null }],
  ])('rejects invalid position: %s', (_label, position) => {
    expect(() => snapToPoint(validPack(), position as any)).toThrow(SelectionInputError);
  });

  it('rejects a non-object position', () => {
    expect(() => snapToPoint(validPack(), null as any)).toThrow(SelectionInputError);
    expect(() => snapToPoint(validPack(), '12,80' as any)).toThrow(SelectionInputError);
  });

  it.each([NaN, Infinity, -Infinity, 'north', {}, []])(
    'rejects invalid heading %s',
    (heading) => {
      expect(() => snapToPoint(validPack(), atKm(42), heading as any)).toThrow(
        SelectionInputError,
      );
    },
  );

  it.each([
    ['gps threshold negative', (pack: any) => { pack.rules.thresholds.gps_max_error_m = -1; }],
    ['gps threshold NaN', (pack: any) => { pack.rules.thresholds.gps_max_error_m = NaN; }],
    ['gps threshold string', (pack: any) => { pack.rules.thresholds.gps_max_error_m = '500'; }],
    ['off-corridor negative', (pack: any) => { pack.rules.thresholds.off_corridor_m = -1; }],
    ['off-corridor NaN', (pack: any) => { pack.rules.thresholds.off_corridor_m = NaN; }],
    ['off-corridor string', (pack: any) => { pack.rules.thresholds.off_corridor_m = '1000'; }],
    ['missing rules', (pack: any) => { delete pack.rules; }],
    ['missing thresholds', (pack: any) => { delete pack.rules.thresholds; }],
    ['points not a sequence', (pack: any) => { pack.points = {}; }],
  ])('rejects invalid pack configuration: %s', (_label, mutate) => {
    const pack = validPack();
    mutate(pack);
    expect(() => snapToPoint(pack, atKm(42))).toThrow(SelectionInputError);
  });

  it.each([
    ['lat out of range', (pack: any) => { pack.points[0].lat = 91; }],
    ['lon out of range', (pack: any) => { pack.points[0].lon = 181; }],
    ['km NaN', (pack: any) => { pack.points[0].km = NaN; }],
    ['km Infinity', (pack: any) => { pack.points[0].km = Infinity; }],
    ['invalid direction', (pack: any) => { pack.points[0].dir = 'X'; }],
    ['empty id', (pack: any) => { pack.points[0].id = ''; }],
    ['non-string id', (pack: any) => { pack.points[0].id = 7; }],
  ])('rejects invalid demand point: %s', (_label, mutate) => {
    const pack = validPack();
    mutate(pack);
    expect(() => snapToPoint(pack, atKm(42))).toThrow(SelectionInputError);
  });

  it('rejects a null pack', () => {
    expect(() => snapToPoint(null as any, atKm(42))).toThrow(SelectionInputError);
  });
});

describe('currentPeriod', () => {
  it('uses [night_from, night_to) for an interval crossing midnight', () => {
    const pack = packWithNight('20:00', '06:00');
    expect(currentPeriod(pack, dateAt(20, 0))).toBe('night');
    expect(currentPeriod(pack, dateAt(19, 59, 59))).toBe('day');
    expect(currentPeriod(pack, dateAt(6, 0))).toBe('day');
    expect(currentPeriod(pack, dateAt(5, 59, 59))).toBe('night');
    expect(currentPeriod(pack, dateAt(0, 0))).toBe('night');
    expect(currentPeriod(pack, dateAt(12, 0))).toBe('day');
  });

  it('handles a non-crossing interval', () => {
    const pack = packWithNight('08:00', '17:00');
    expect(currentPeriod(pack, dateAt(8, 0))).toBe('night');
    expect(currentPeriod(pack, dateAt(16, 59, 59))).toBe('night');
    expect(currentPeriod(pack, dateAt(17, 0))).toBe('day');
    expect(currentPeriod(pack, dateAt(7, 59, 59))).toBe('day');
    expect(currentPeriod(pack, dateAt(0, 0))).toBe('day');
  });

  it('never treats equal endpoints as night', () => {
    const pack = packWithNight('08:00', '08:00');
    expect(currentPeriod(pack, dateAt(8, 0))).toBe('day');
    expect(currentPeriod(pack, dateAt(9, 0))).toBe('day');
    expect(currentPeriod(pack, dateAt(7, 59))).toBe('day');
  });

  it('handles midnight endpoints', () => {
    const fullDay = packWithNight('00:00', '23:59');
    expect(currentPeriod(fullDay, dateAt(0, 0))).toBe('night');
    expect(currentPeriod(fullDay, dateAt(23, 58))).toBe('night');
    expect(currentPeriod(fullDay, dateAt(23, 59))).toBe('day');

    const toMidnight = packWithNight('23:00', '00:00');
    expect(currentPeriod(toMidnight, dateAt(23, 0))).toBe('night');
    expect(currentPeriod(toMidnight, dateAt(23, 59))).toBe('night');
    expect(currentPeriod(toMidnight, dateAt(0, 0))).toBe('day');
  });

  it.each(['24:00', '12:60', '7:00', '12', '', '12:0', 'ab:cd', null, undefined])(
    'rejects malformed night_from %s',
    (value) => {
      expect(() => currentPeriod(packWithNight(value, '06:00'), dateAt(12, 0))).toThrow(
        SelectionInputError,
      );
    },
  );

  it.each(['24:00', '12:60', '7:00', '12', '', '12:0', 'ab:cd', null, undefined])(
    'rejects malformed night_to %s',
    (value) => {
      expect(() => currentPeriod(packWithNight('20:00', value), dateAt(12, 0))).toThrow(
        SelectionInputError,
      );
    },
  );

  it('rejects missing or invalid speed configuration', () => {
    const missingSpeed = cloneFixture();
    delete missingSpeed.speed;
    expect(() => currentPeriod(missingSpeed, dateAt(12, 0))).toThrow(SelectionInputError);

    const missingFrom = cloneFixture();
    delete missingFrom.speed.night_from;
    expect(() => currentPeriod(missingFrom, dateAt(12, 0))).toThrow(SelectionInputError);
  });

  it.each([
    ['invalid Date', new Date('not a date')],
    ['null', null],
    ['string', '2026-01-01'],
    ['number', 123],
    ['plain object', {}],
  ])('rejects an invalid nowLocal: %s', (_label, value) => {
    expect(() => currentPeriod(packWithNight('20:00', '06:00'), value as any)).toThrow(
      SelectionInputError,
    );
  });

  it('rejects a null pack', () => {
    expect(() => currentPeriod(null as any, dateAt(12, 0))).toThrow(SelectionInputError);
  });
});
