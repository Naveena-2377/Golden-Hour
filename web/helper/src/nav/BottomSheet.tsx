// Live navigation bottom sheet (DESIGN_SPEC 4.5, MOTION.md section 6). Pointer drag on the handle with rubber-band
// resistance above the expanded point, two snap points (collapsed: ETA; expanded: actions). Moves with transform only.
// The handle is a button, so keyboard users toggle it with Enter or Space.
import { useEffect, useRef, useState, type PointerEvent, type ReactNode } from 'react';
import { heightOf, offsetFor, rubberBand, settleTarget, snapPoints, type SnapName } from './sheetSnap';

interface DragState { startY: number; startH: number; raw: number; lastY: number; lastT: number; v: number; moved: boolean }
/** A pointer that has been still this long before release counts as zero velocity. */
const STILL_MS = 80;
/** Movement under this many px is a tap, not a drag. */
const TAP_SLOP_PX = 4;

export function BottomSheet({ label, testId, initial = 'collapsed', labels, children }: {
  label: string; testId: string; initial?: SnapName; labels: { expand: string; collapse: string };
  children: (s: { expanded: boolean }) => ReactNode;
}) {
  const [vh, setVh] = useState(() => (typeof window !== 'undefined' ? window.innerHeight : 800));
  useEffect(() => {
    const onResize = () => setVh(window.innerHeight);
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);
  const snaps = snapPoints(vh);
  const [snap, setSnap] = useState<SnapName>(initial);
  const [dragH, setDragH] = useState<number | null>(null);
  const drag = useRef<DragState | null>(null);
  const suppressClick = useRef(false);

  const visible = dragH ?? heightOf(snap, snaps);
  const expanded = snap === 'expanded';

  const onDown = (e: PointerEvent<HTMLButtonElement>) => {
    const h = heightOf(snap, snaps);
    drag.current = { startY: e.clientY, startH: h, raw: h, lastY: e.clientY, lastT: performance.now(), v: 0, moved: false };
    e.currentTarget.setPointerCapture?.(e.pointerId);
  };

  const onMove = (e: PointerEvent<HTMLButtonElement>) => {
    const d = drag.current;
    if (!d) return;
    const now = performance.now();
    const dt = now - d.lastT;
    if (dt > 0) d.v = (d.lastY - e.clientY) / dt;          // positive: the sheet is growing (upward drag)
    d.lastY = e.clientY;
    d.lastT = now;
    const dy = d.startY - e.clientY;
    if (Math.abs(dy) > TAP_SLOP_PX) d.moved = true;
    d.raw = d.startH + dy;
    setDragH(rubberBand(d.raw, snaps));
  };

  const onUp = () => {
    const d = drag.current;
    if (!d) return;
    drag.current = null;
    const still = performance.now() - d.lastT > STILL_MS;
    setSnap(settleTarget(d.raw, still ? 0 : d.v, snaps));
    setDragH(null);
    if (d.moved) suppressClick.current = true;             // the click that follows a drag is not a toggle
  };

  const onClick = () => {
    if (suppressClick.current) { suppressClick.current = false; return; }
    setSnap((s) => (s === 'expanded' ? 'collapsed' : 'expanded'));
  };

  return (
    <section
      className={`gh-sheet gh-sheet--floating${dragH !== null ? ' gh-sheet--dragging' : ''}`}
      aria-label={label}
      data-testid={testId}
      data-snap={snap}
      style={{ height: snaps.expanded, transform: `translateY(${offsetFor(visible, snaps)}px)` }}
    >
      <button
        type="button"
        className="gh-sheet__grab"
        aria-label={expanded ? labels.collapse : labels.expand}
        aria-expanded={expanded}
        data-testid="sheet-grab"
        onPointerDown={onDown}
        onPointerMove={onMove}
        onPointerUp={onUp}
        onPointerCancel={onUp}
        onClick={onClick}
      >
        <span className="gh-sheet__handle" aria-hidden="true" />
      </button>
      <div className="gh-sheet__content">{children({ expanded })}</div>
    </section>
  );
}
