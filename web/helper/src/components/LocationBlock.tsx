// Incident location, large enough to read out to 108 (FR-04). This is the original incident location, not the moving GPS.
import type { Pack, PackPoint } from 'engine';
import { dataLang, useLang, useT } from '../i18n';

export function LocationBlock({ pack, point, coords }: { pack: Pack; point: PackPoint; coords?: { lat: number; lon: number } }) {
  const t = useT(); const lang = useLang();
  const c = coords ?? { lat: point.lat, lon: point.lon };
  return (
    <section className="gh-card" aria-label={t('location.title')} data-testid="location-block">
      <span className="gh-small"><strong>{t('location.read')}</strong></span>
      <div data-testid="loc-main" style={{ fontSize: 22, fontWeight: 700 }}>{pack.corridor.highway} · {t('location.km', { n: point.km })}</div>
      <div style={{ fontWeight: 600 }}>{pack.corridor.dir_labels[point.dir][dataLang(lang)]}</div>
      <div className="gh-small" data-testid="loc-coords">{t('location.coords', { lat: c.lat.toFixed(5), lon: c.lon.toFixed(5) })}</div>
    </section>
  );
}
