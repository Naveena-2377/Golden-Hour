// @vitest-environment jsdom
// "Emergency hospital" must appear only when the pack records is_emergency === true (not for false or missing values).
import { describe, it, expect, afterEach } from 'vitest';
import { render, screen, cleanup, within } from '@testing-library/react';
import { LangContext } from '../src/i18n';
import { HospitalCard } from '../src/components/HospitalCard';
import { WayOneScreen } from '../src/screens/WayOne';
import { showsEmergencyLabel } from '../src/lib/evidence';
import type { LegView } from '../src/lib/resultView';

afterEach(cleanup);

const LABEL = 'Emergency hospital';

function hospital(extra: Record<string, unknown>) {
  return {
    name: { en: 'Test Hospital, Kancheepuram TN.', ta: '' },
    lat: 12.97, lon: 79.97, level: 1, ownership: 'private', phone: null,
    verification: 'designated_not_verified', source: 'test', source_date: '2026-12-18',
    ...extra,
  };
}

function leg(extra: Record<string, unknown>): LegView {
  return {
    id: 'T1', hospital: hospital(extra) as unknown as LegView['hospital'],
    seconds: 420, metres: 6900, minutes: 7, km: '6.9', stage: 0, stale: false,
  };
}

describe('showsEmergencyLabel', () => {
  it('is true only for is_emergency === true', () => {
    expect(showsEmergencyLabel({ is_emergency: true })).toBe(true);
    expect(showsEmergencyLabel({ is_emergency: false })).toBe(false);
    expect(showsEmergencyLabel({ is_emergency: null })).toBe(false);
    expect(showsEmergencyLabel({})).toBe(false);
  });
});

describe('HospitalCard emergency label', () => {
  const render1 = (extra: Record<string, unknown>) =>
    render(<LangContext.Provider value="en"><HospitalCard leg={leg(extra)} primary /></LangContext.Provider>);

  it('shows the label when is_emergency is true', () => {
    render1({ is_emergency: true });
    expect(screen.getByText(new RegExp(LABEL))).toBeTruthy();
  });

  it('does not show the label when is_emergency is false', () => {
    render1({ is_emergency: false });
    expect(screen.queryByText(new RegExp(LABEL))).toBeNull();
  });

  it('does not show the label when is_emergency is missing', () => {
    render1({});
    expect(screen.queryByText(new RegExp(LABEL))).toBeNull();
  });

  it('keeps the level and ownership line intact without the label', () => {
    render1({ is_emergency: false });
    const line = screen.getByText(/Level 1/);
    expect(line.textContent).toBe('Level 1 · Private');
  });

  it('keeps the separators when the label is shown', () => {
    render1({ is_emergency: true });
    expect(screen.getByText(/Level 1/).textContent).toBe('Level 1 · Private · Emergency hospital');
  });
});

describe('Way 1 candidate emergency chip', () => {
  // Minimal state: WayOne reads answers for first aid and the referral candidates. Ambulance is not yet recorded.
  const state = { answers: {}, facts: {} } as never;
  const wf = { destinationId: undefined, ambulance: undefined, overrides: [] } as never;
  const candidate = (id: string, extra: Record<string, unknown>) => ({
    id, hospital: hospital(extra) as unknown as LegView['hospital'], seconds: 420, km: 6.9, metres: 6900, minutes: 7, stage: 0, stale: false,
  });
  const renderWayOne = (candidates: unknown[]) =>
    render(
      <LangContext.Provider value="en">
        <WayOneScreen
          state={state} wf={wf} referral={{ candidates } as never} facts={{}}
          onStatus={() => {}} onSelect={() => {}} onOverride={() => {}} onOpenHandover={() => {}} onBack={() => {}}
        />
      </LangContext.Provider>,
    );

  it('shows the chip on a candidate with is_emergency true', () => {
    renderWayOne([candidate('A', { is_emergency: true })]);
    const row = screen.getByTestId('way1-cand-A');
    expect(within(row).getByText(LABEL)).toBeTruthy();
  });

  it('shows no chip on candidates with is_emergency false or missing, even the first one', () => {
    renderWayOne([candidate('A', { is_emergency: false }), candidate('B', {})]);
    expect(within(screen.getByTestId('way1-cand-A')).queryByText(LABEL)).toBeNull();
    expect(within(screen.getByTestId('way1-cand-B')).queryByText(LABEL)).toBeNull();
  });
});
