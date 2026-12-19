// @vitest-environment jsdom
// Bottom sheet snap selection (MOTION.md section 6). Pure functions first, then the handle toggle.
import { describe, it, expect, afterEach } from 'vitest';
import { render, screen, fireEvent, cleanup } from '@testing-library/react';
import { snapPoints, rubberBand, nearestSnap, settleTarget, offsetFor, COLLAPSED_PX, RUBBER_BAND, FLICK_PX_PER_MS } from '../../src/nav/sheetSnap';
import { BottomSheet } from '../../src/nav/BottomSheet';

afterEach(cleanup);

const S = snapPoints(844);   // 390 x 844 viewport

describe('snap points', () => {
  it('collapsed is the fixed handle-and-ETA height; expanded is 56% of the viewport', () => {
    expect(S.collapsed).toBe(COLLAPSED_PX);
    expect(S.expanded).toBe(Math.round(844 * 0.56));
    expect(S.expanded).toBeGreaterThan(S.collapsed);
  });

  it('a very short viewport still keeps expanded above collapsed', () => {
    const tiny = snapPoints(100);
    expect(tiny.expanded).toBeGreaterThan(tiny.collapsed);
  });
});

describe('rubber band', () => {
  it('inside the range the sheet follows the finger one to one', () => {
    expect(rubberBand(300, S)).toBe(300);
    expect(rubberBand(S.collapsed, S)).toBe(S.collapsed);
    expect(rubberBand(S.expanded, S)).toBe(S.expanded);
  });

  it('above the expanded point the movement is resisted by 0.35', () => {
    const over = 100;
    expect(RUBBER_BAND).toBe(0.35);
    expect(rubberBand(S.expanded + over, S)).toBeCloseTo(S.expanded + over * 0.35, 6);
  });

  it('below the collapsed point the movement is resisted too', () => {
    expect(rubberBand(S.collapsed - 40, S)).toBeCloseTo(S.collapsed - 40 * 0.35, 6);
  });

  it('resistance grows the drag but never reaches the raw finger position', () => {
    const shown = rubberBand(S.expanded + 400, S);
    expect(shown).toBeGreaterThan(S.expanded);
    expect(shown).toBeLessThan(S.expanded + 400);
  });
});

describe('snap selection', () => {
  it('nearest point wins when the release is slow', () => {
    expect(nearestSnap(S.collapsed + 20, S)).toBe('collapsed');
    expect(nearestSnap(S.expanded - 20, S)).toBe('expanded');
  });

  it('a slow release uses the nearest point, with ties going to collapsed', () => {
    expect(settleTarget(S.collapsed + 20, 0, S)).toBe('collapsed');
    const mid = (S.collapsed + S.expanded) / 2;
    expect(nearestSnap(mid, S)).toBe('collapsed');
  });

  it('an upward flick goes to expanded even from close to collapsed', () => {
    expect(settleTarget(S.collapsed + 5, FLICK_PX_PER_MS + 0.1, S)).toBe('expanded');
  });

  it('a downward flick goes to collapsed even from close to expanded', () => {
    expect(settleTarget(S.expanded - 5, -(FLICK_PX_PER_MS + 0.1), S)).toBe('collapsed');
  });

  it('a velocity at the threshold is not a flick', () => {
    expect(settleTarget(S.collapsed + 5, FLICK_PX_PER_MS, S)).toBe('collapsed');
  });

  it('a release above the expanded point settles on expanded', () => {
    expect(settleTarget(rubberBand(S.expanded + 300, S), 0, S)).toBe('expanded');
  });
});

describe('visible offset', () => {
  it('collapsed shows exactly the collapsed height above the bottom edge', () => {
    const shift = offsetFor(S.collapsed, S);
    expect(S.expanded - shift).toBe(S.collapsed);
  });
  it('expanded has no offset, and an over-drag never moves the sheet below its resting place', () => {
    expect(offsetFor(S.expanded, S)).toBe(0);
    expect(offsetFor(S.expanded + 50, S)).toBe(0);
  });
});

describe('BottomSheet handle', () => {
  it('starts collapsed, expands on click, collapses on a second click, and labels the handle', () => {
    render(
      <BottomSheet label="Hospital A" testId="sheet" labels={{ expand: 'Show actions', collapse: 'Hide actions' }}>
        {({ expanded }) => <p>{expanded ? 'actions visible' : 'eta only'}</p>}
      </BottomSheet>,
    );
    const sheet = screen.getByTestId('sheet');
    const grab = screen.getByTestId('sheet-grab');
    expect(sheet.getAttribute('data-snap')).toBe('collapsed');
    expect(grab.getAttribute('aria-label')).toBe('Show actions');
    expect(grab.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(grab);
    expect(sheet.getAttribute('data-snap')).toBe('expanded');
    expect(screen.getByText('actions visible')).toBeTruthy();
    expect(grab.getAttribute('aria-label')).toBe('Hide actions');
    fireEvent.click(grab);
    expect(sheet.getAttribute('data-snap')).toBe('collapsed');
  });

  it('the sheet moves with transform only, not height', () => {
    render(<BottomSheet label="A" testId="sheet" labels={{ expand: 'e', collapse: 'c' }}>{() => <p>x</p>}</BottomSheet>);
    const sheet = screen.getByTestId('sheet') as HTMLElement;
    expect(sheet.style.transform).toMatch(/^translateY\(\d+px\)$/);
    expect(sheet.style.height).toMatch(/^\d+px$/);
  });
});
