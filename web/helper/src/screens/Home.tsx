// Landing (spec screen 1): headline, red start pill, Call 108 and Find Hospitals cards. The hero image is not used until the owner approves it (docs/v2/design/DESIGN_SPEC.md section 4.1).
import { PillButton } from '../components/PillButton';
import { Shell } from '../components/Shell';
import { LangSelect } from '../components/LangSelect';
import { useCallSimulation } from '../components/CallSimulation';
import { IconArrow, IconHospital, IconPhone } from '../components/Icons';
import { Notice } from '../components/Banner';
import { useT } from '../i18n';

export function HomeScreen({ onStart, onFindHospitals, staleDays }: { onStart: () => void; onFindHospitals: () => void; staleDays: number | null }) {
  const t = useT(); const call = useCallSimulation();
  return (
    <Shell screen="HOME" hideLang>
      <section className="gh-hero" aria-label={t('landing.brand')} data-testid="landing-hero">
        <div className="gh-hero__bar">
          <span className="gh-wordmark">{t('landing.brand')}</span>
          <LangSelect />
        </div>
        <h1 className="gh-display">{t('landing.headline')}</h1>
        <p className="gh-hero__sub">{t('landing.sub')}</p>
      </section>
      <PillButton variant="red" data-testid="start" onClick={onStart}>
        {t('landing.start')}<IconArrow size={20} />
      </PillButton>
      <div className="gh-grid-2">
        <button type="button" className="gh-tile-card" data-testid="home-call-108" onClick={() => call({ kind: '108' })}>
          <span style={{ color: 'var(--gh-red)' }}><IconPhone size={26} /></span>
          <span>{t('landing.call108')}</span>
          <span className="gh-small" style={{ fontWeight: 400, fontSize: 14 }}>{t('landing.call108Sub')}</span>
        </button>
        <button type="button" className="gh-tile-card" data-testid="home-find-hospitals" onClick={onFindHospitals}>
          <span><IconHospital size={26} /></span>
          <span>{t('landing.findHospitals')}</span>
          <span className="gh-small" style={{ fontWeight: 400, fontSize: 14 }}>{t('landing.findSub')}</span>
        </button>
      </div>
      <p className="gh-small" data-testid="scene-safety">{t('landing.safety')}</p>
      {staleDays !== null && <Notice testId="stale-warning">{t('stale.warning', { n: staleDays })}</Notice>}
    </Shell>
  );
}
