// Bottom sheet snap maths (MOTION.md section 6). Pure: no DOM, no React.
// Heights are the visible height of the sheet in px, measured from the bottom of the screen.
// Two snap points: collapsed (handle and ETA) and expanded (actions and the emergency pill).
export type SnapName = 'collapsed' | 'expanded';
export interface SnapPoints { collapsed: number; expanded: number }

export const COLLAPSED_PX = 150;
export const EXPANDED_RATIO = 0.36;
/** Share of a drag past a snap point that the sheet follows. */
export const RUBBER_BAND = 0.35;
/** Release velocity (px per ms) above which a flick goes to the next snap point in its direction. */
export const FLICK_PX_PER_MS = 0.5;

export function snapPoints(viewportH: number): SnapPoints {
  const expanded = Math.max(COLLAPSED_PX + 1, Math.round(viewportH * EXPANDED_RATIO));
  return { collapsed: COLLAPSED_PX, expanded };
}

export function heightOf(name: SnapName, s: SnapPoints): number {
  return s[name];
}

/** Height shown during a drag. Inside the range it follows the finger 1:1. Past a snap point it is resisted. */
export function rubberBand(h: number, s: SnapPoints): number {
  if (h > s.expanded) return s.expanded + (h - s.expanded) * RUBBER_BAND;
  if (h < s.collapsed) return s.collapsed - (s.collapsed - h) * RUBBER_BAND;
  return h;
}

/** The snap point nearest to a height. Ties go to the collapsed point. */
export function nearestSnap(h: number, s: SnapPoints): SnapName {
  return Math.abs(h - s.expanded) < Math.abs(h - s.collapsed) ? 'expanded' : 'collapsed';
}

/**
 * Where a released drag settles. velocity is positive when the sheet is growing (an upward drag).
 * A fast flick goes to the other snap point in its direction, whatever the distance. Otherwise the nearest point wins.
 */
export function settleTarget(h: number, velocity: number, s: SnapPoints): SnapName {
  if (velocity > FLICK_PX_PER_MS) return 'expanded';
  if (velocity < -FLICK_PX_PER_MS) return 'collapsed';
  return nearestSnap(h, s);
}

/** translateY that places a sheet of `expanded` height so only `visibleH` px show above the bottom edge. */
export function offsetFor(visibleH: number, s: SnapPoints): number {
  return Math.max(0, s.expanded - visibleH);
}
