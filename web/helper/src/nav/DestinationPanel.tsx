// Bottom sheet content for live navigation (DESIGN_SPEC 4.5). Presentational only. The sheet (nav/BottomSheet.tsx) owns the
// handle and the surface; this panel shows the ETA line, and the action row only when the sheet is expanded.
// The ETA is red only when it is a road estimate. Otherwise it reads "ETA unavailable".
// The emergency call button is not here: it belongs to the shell.
import { kmFromMetres, minutesFromSeconds } from '../lib/time';
import { navT, type NavLang } from './strings';

export type PanelAction = 'route' | 'hospital' | 'report';

export interface EtaValue {
  seconds: number;
  /** Must be true for the value to be shown. A straight-line value is never an ETA. */
  road: boolean;
}

export interface DestinationPanelProps {
  lang: NavLang;
  destinationName: string | null;
  eta: EtaValue | null;
  distanceM: number | null;
  distanceIsRoad: boolean;
  /** True when no road route could be obtained: shows "Route unavailable" next to "ETA unavailable". */
  routeUnavailable?: boolean;
  activeAction?: PanelAction;
  onAction?(action: PanelAction): void;
  /** False in the collapsed snap point: only the ETA line shows. */
  showActions?: boolean;
}

const RED_TEXT = '#DD0000';
const INK = '#1B1B1A';

const buttonBase = {
  flex: 1,
  minHeight: 44,
  borderRadius: 999,
  border: 'none',
  fontSize: 15,
  fontWeight: 600,
  cursor: 'pointer',
  fontFamily: 'inherit',
} as const;

export function DestinationPanel(p: DestinationPanelProps) {
  const roadEta = p.eta !== null && p.eta.road;
  const actions: PanelAction[] = ['route', 'hospital', 'report'];
  return (
    <section aria-label={p.destinationName ?? undefined} style={{ padding: '0 20px' }}>
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, flexWrap: 'wrap' }}>
        {roadEta && p.eta ? (
          <span data-testid="nav-eta" data-road="true" style={{ fontSize: 36, fontWeight: 700, color: RED_TEXT, lineHeight: 1.05 }}>
            {minutesFromSeconds(p.eta.seconds)} {navT(p.lang, 'min')}
          </span>
        ) : (
          <span data-testid="nav-eta" data-road="false" style={{ fontSize: 17, fontWeight: 600, color: '#6B6B6B' }}>
            {navT(p.lang, 'etaUnavailable')}
          </span>
        )}
        {p.routeUnavailable && (
          <span data-testid="nav-route-unavailable" style={{ fontSize: 15, fontWeight: 600, color: INK }}>
            {navT(p.lang, 'routeUnavailable')}
          </span>
        )}
        {p.distanceM !== null && (
          <span data-testid="nav-distance" style={{ fontSize: 16, color: INK }}>
            ({kmFromMetres(p.distanceM)} {navT(p.lang, 'km')}
            {p.distanceIsRoad ? '' : `, ${navT(p.lang, 'straightLine')}`})
          </span>
        )}
      </div>
      {p.destinationName && (
        <div style={{ fontSize: 15, color: '#6B6B6B', marginTop: 4 }}>{navT(p.lang, 'to', { name: p.destinationName })}</div>
      )}
      {p.showActions !== false && <div role="group" aria-label={navT(p.lang, 'route')} style={{ display: 'flex', gap: 10, marginTop: 16 }}>
        {actions.map((a) => {
          const active = p.activeAction === a;
          return (
            <button
              key={a}
              type="button"
              aria-pressed={active}
              onClick={() => p.onAction?.(a)}
              style={{
                ...buttonBase,
                background: active ? INK : '#F5F6F6',
                color: active ? '#FFFFFF' : INK,
              }}
            >
              {navT(p.lang, a)}
            </button>
          );
        })}
      </div>}
    </section>
  );
}
