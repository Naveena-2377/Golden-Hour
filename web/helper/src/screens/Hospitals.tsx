// Hospitals tab: the demo pack list. Shows what the source documents, never live status. No route times without an incident.
import type { Pack } from 'engine';
import { Shell } from '../components/Shell';
import { Chip } from '../components/Chip';
import { EvidenceChip } from '../components/Evidence';
import { dataLang, useLang, useT } from '../i18n';
import { evidenceForVerification } from '../lib/evidence';
import { IconBack } from '../components/Icons';

export function HospitalsScreen({ pack, onBack }: { pack: Pack; onBack?: () => void }) {
  const t = useT(); const lang = useLang();
  const list = Object.entries(pack.hospitals);
  return (
    <Shell screen="HOSPITALS">
      {onBack && <button type="button" className="gh-icon-button" aria-label={t('common.back')} data-testid="back" onClick={onBack} style={{ alignSelf: 'flex-start' }}><IconBack /></button>}
      <h1 data-testid="hospitals-title">{t('hospitals.title')}</h1>
      <p className="gh-muted">{t('hospitals.sub')}</p>
      <div className="gh-stack" data-testid="hospitals-list">
        {list.map(([id, h]) => (
          <article key={id} className="gh-card" data-testid="hospital-row" data-hospital={id}>
            <div className="gh-hosp-row">
              <span style={{ fontWeight: 600 }}>{h.name[dataLang(lang)]}</span>
              <Chip>{t('hospitals.level', { n: h.level })}</Chip>
            </div>
            <div className="gh-hosp-row">
              <span className="gh-small">{t(h.ownership === 'gov' ? 'hospitals.gov' : 'hospitals.private')}</span>
              <span className="gh-small" data-testid="hospital-eta">{t('hospitals.eta')}</span>
            </div>
            <div className="gh-hosp-row">
              <EvidenceChip kind={evidenceForVerification(h.verification)} />
              <EvidenceChip kind="demo" />
            </div>
          </article>
        ))}
      </div>
    </Shell>
  );
}
