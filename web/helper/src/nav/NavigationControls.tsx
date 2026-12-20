// Status strip for live navigation: stale GPS, offline fallback, rerouting, accuracy. Presentational only.
// Banners use role="status" so screen readers announce them.
import { navT, type NavLang } from './strings';
import type { GpsPermission, GpsStatus } from './useLiveGps';

export interface NavigationControlsProps {
  lang: NavLang;
  gpsStatus: GpsStatus;
  permission: GpsPermission;
  stale: boolean;
  accuracyM: number | null;
  accuracyWarning: boolean;
  lastFixAgeS: number | null;
  offlineFallback: boolean;
  /** True when no road route could be obtained (nothing drawn, no ETA). */
  routeUnavailable: boolean;
  rerouting: boolean;
}

const bannerStyle = {
  margin: '0 16px 8px',
  padding: '10px 14px',
  borderRadius: 14,
  background: '#FFFFFF',
  color: '#1B1B1A',
  fontSize: 14,
  fontWeight: 600,
  boxShadow: '0 1px 2px rgba(0,0,0,.04), 0 8px 24px rgba(0,0,0,.08)',
} as const;

export function NavigationControls(p: NavigationControlsProps) {
  const banners: string[] = [];
  if (p.gpsStatus === 'denied' || p.permission === 'denied') banners.push(navT(p.lang, 'deniedBanner'));
  if (p.stale) banners.push(navT(p.lang, 'staleBanner'));
  if (p.offlineFallback) banners.push(navT(p.lang, 'offlineBanner'));
  if (p.routeUnavailable) banners.push(navT(p.lang, 'roadUnavailableBanner'));
  if (p.rerouting) banners.push(navT(p.lang, 'rerouting'));

  const accuracyLine = p.accuracyM === null
    ? navT(p.lang, 'noFix')
    : `${navT(p.lang, p.accuracyWarning ? 'lowAccuracy' : 'accuracy', { m: Math.round(p.accuracyM) })}${
        p.lastFixAgeS !== null ? ` · ${navT(p.lang, 'lastFix', { s: Math.round(p.lastFixAgeS) })}` : ''}`;

  return (
    <div data-testid="nav-controls" style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
      {banners.map((text) => (
        <div key={text} role="status" style={bannerStyle}>{text}</div>
      ))}
      <div style={{ margin: '0 16px', fontSize: 13, color: p.accuracyWarning ? '#1B1B1A' : '#6B6B6B', fontWeight: p.accuracyWarning ? 600 : 400 }}>
        {accuracyLine}
      </div>
    </div>
  );
}
