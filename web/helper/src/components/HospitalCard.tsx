// OWNER: M4. FR-12: name, level, gov/private, time, distance, verification status, data date. Never hide the verification warning.
import { useLang, useT, dataLang } from '../i18n';
import type { LegView } from '../lib/resultView';

export function HospitalCard({ leg, primary, dataDate }: { leg: LegView; primary?: boolean; dataDate?: string }) {
  const t = useT(); const lang = useLang(); const h = leg.hospital;
  return (
    <article className="card stack hcard" data-testid={primary ? 'hospital-primary' : `hospital-${leg.id}`} data-hospital={leg.id}>
      <h2 className="hname">{h.name[dataLang(lang)]}</h2>
      <div className="chips">
        <span className="chip">{t('result.level', { n: h.level })}</span>
        <span className="chip">{t(h.ownership === 'gov' ? 'result.gov' : 'result.private')}</span>
        <span className="chip chip--strong" data-testid="eta">{t('result.minutes', { n: leg.minutes })}</span>
        <span className="chip">{t('result.km', { n: leg.km })}</span>
      </div>
      <p className="small" style={{ margin: 0 }} data-testid="verification">
        <strong>{t(`result.verification.${h.verification}`)}</strong>
        {leg.stale && <> · {t('result.verification.stale')}</>}
        {' · '}{t('result.data_date', { date: dataDate ?? h.source_date })}
      </p>
    </article>
  );
}
