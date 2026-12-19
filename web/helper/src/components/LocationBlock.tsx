// OWNER: M4. FR-04: highway, kilometre, direction and coordinates in large text, to read out to 108.
import type { Pack, PackPoint } from 'engine';
import { useLang, useT, dataLang } from '../i18n';

export function LocationBlock({ pack, point, coords }: { pack: Pack; point: PackPoint; coords?: { lat: number; lon: number } }) {
  const t = useT(); const lang = useLang();
  const c = coords ?? { lat: point.lat, lon: point.lon };
  return (
    <section className="card stack" aria-label={t('location.title')} data-testid="location-block">
      <span className="small"><strong>{t('location.read')}</strong></span>
      <div className="bigtext" data-testid="loc-main">{pack.corridor.highway} · {t('location.km', { n: point.km })}</div>
      <div className="bigtext bigtext--sub">{pack.corridor.dir_labels[point.dir][dataLang(lang)]}</div>
      <div className="small" data-testid="loc-coords">{t('location.coords', { lat: c.lat.toFixed(5), lon: c.lon.toFixed(5) })}</div>
    </section>
  );
}
