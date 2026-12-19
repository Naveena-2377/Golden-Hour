// @vitest-environment jsdom
// ETA display (DESIGN_SPEC section 6, workflow step 22). Red only for a routing-service road estimate.
// A pack-derived time is grey and labelled as an estimate. A missing time reads "ETA unavailable".
import { describe, it, expect, afterEach } from 'vitest';
import type { ReactElement } from 'react';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { render, screen, cleanup } from '@testing-library/react';
import { LangContext } from '../src/i18n';
import { EtaText } from '../src/components/EtaText';
import { V2 } from '../src/i18n/v2';

afterEach(cleanup);

const wrap = (ui: ReactElement) => render(<LangContext.Provider value="en">{ui}</LangContext.Provider>);
const css = readFileSync(join(process.cwd(), 'src/styles/base.css'), 'utf8');

describe('EtaText', () => {
  it('a pack-derived time shows in grey with the estimate label, never as a road ETA', () => {
    wrap(<EtaText seconds={1320} />);
    const el = screen.getByTestId('eta');
    expect(el.getAttribute('data-source')).toBe('pack');
    expect(el.getAttribute('data-road')).toBe('false');
    expect(el.className).toContain('gh-eta--pack');
    expect(el.className).not.toContain('gh-eta--road');
    expect(el.textContent).toContain('22 min');
    expect(el.textContent).toContain('Estimate from pack, not live routing');
  });

  it('a routing-service road estimate (road: true) is the only red ETA', () => {
    wrap(<EtaText seconds={720} road />);
    const el = screen.getByTestId('eta');
    expect(el.getAttribute('data-source')).toBe('routing');
    expect(el.className).toContain('gh-eta--road');
    expect(el.textContent).toBe('12 min');
    expect(el.textContent).not.toContain('Estimate');
  });

  it('a missing or zero time reads ETA unavailable in grey', () => {
    wrap(<EtaText seconds={null} />);
    expect(screen.getByTestId('eta').textContent).toBe('ETA unavailable');
    expect(screen.getByTestId('eta').className).toContain('gh-eta--unavailable');
  });

  it('compact rows render spans inside a button without red for pack times', () => {
    wrap(<button type="button"><EtaText seconds={1320} compact testId="row-eta" /></button>);
    const el = screen.getByTestId('row-eta');
    expect(el.tagName).toBe('SPAN');
    expect(el.className).toContain('gh-eta-inline--pack');
    expect(el.className).not.toContain('gh-eta-inline--road');
  });
});

describe('CSS keeps pack times grey', () => {
  it('the pack ETA class sets grey, and only the road class uses the red text token', () => {
    const pack = css.match(/\.gh-eta--pack \{[^}]*\}/)?.[0] ?? '';
    expect(pack).toContain('var(--gh-grey-600)');
    expect(pack).not.toContain('red');
    const road = css.match(/\.gh-eta--road[^{]*\{[^}]*\}/)?.[0] ?? '';
    expect(road).toContain('var(--gh-red-text)');
    expect(css).not.toMatch(/gh-eta-inline--pack[^{]*\{[^}]*red/);
  });
});

describe('copy for the pack estimate', () => {
  it('has English, Tamil and Tanglish strings', () => {
    expect(V2.en['eta.pack']).toBe('Estimate from pack, not live routing');
    expect(V2.ta['eta.pack']).toBeTruthy();
    expect(V2.tg['eta.pack']).toBeTruthy();
  });
});
