// Recommended hospital card (spec screen 4). ETA is red only for a road estimate; otherwise "ETA unavailable".
// The Recommended badge is passed in by the caller, which decides it from the referral status.
import { useLang, useT, dataLang } from '../i18n';
import type { LegView } from '../lib/resultView';
import { etaMinutes, isRoadEta } from '../lib/eta';
import { evidenceForVerification } from '../lib/evidence';
import { EvidenceChip } from './Evidence';
import { IconHospital } from './Icons';

export function HospitalCard({ leg, primary, recommended, dataDate }: { leg: LegView; primary?: boolean; recommended?: boolean; dataDate?: string }) {
  const t = useT(); const lang = useLang(); const h = leg.hospital;
  const road = isRoadEta({ seconds: leg.seconds, metres: leg.metres });
  const ev = evidenceForVerification(h.verification);
  return (
    <article className="gh-hcard" data-testid={primary ? 'hospital-primary' : `hospital-${leg.id}`} data-hospital={leg.id}>
      {recommended && <span className="gh-badge-recommended" data-testid="recommended-badge">{t('referral.recommended')}</span>}
      <div className="gh-hcard__head">
        <span className="gh-hcard__icon"><IconHospital size={24} /></span>
        <div style={{ paddingRight: recommended ? 92 : 0 }}>
          <h2 className="gh-card__title" data-testid="hospital-name">{h.name[dataLang(lang)]}</h2>
          <p className="gh-small">{t('hospitals.level', { n: h.level })} · {t(h.ownership === 'gov' ? 'hospitals.gov' : 'hospitals.private')} · {t('referral.emergency')}</p>
        </div>
      </div>
      <div className="gh-facts">
        <div>
          {road
            ? <div className="gh-eta gh-eta--road" data-testid="eta" data-road="true">{t('result.minutes', { n: etaMinutes(leg.seconds) })}</div>
            : <div className="gh-eta gh-eta--unavailable" data-testid="eta" data-road="false">{t('hospitals.eta')}</div>}
          <div className="gh-small">{t('referral.eta')}</div>
        </div>
        <div>
          <div className="gh-eta" style={{ fontSize: 20 }} data-testid="distance">{t('result.km', { n: leg.km })}</div>
          <div className="gh-small">{t('referral.distance')}</div>
        </div>
      </div>
      <div className="gh-hosp-row" style={{ alignItems: 'flex-start' }}>
        <div className="gh-stack" style={{ gap: 6 }}>
          <EvidenceChip kind={ev} />
          <p className="gh-small" data-testid="verification">
            {t('evidence.notLiveCap')}
            {leg.stale && <> · {t('result.verification.stale')}</>}
          </p>
          <p className="gh-small" data-testid="data-date">{t('referral.source', { source: h.source, date: dataDate ?? h.source_date })}</p>
        </div>
        {primary && <span className="gh-chip gh-chip--demo" style={{ fontSize: 10 }}>{t('evidence.demo')}</span>}
      </div>
    </article>
  );
}
