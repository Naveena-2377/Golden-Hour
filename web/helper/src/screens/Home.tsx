// Landing (spec screen 1): full-bleed hero, headline, red start pill, Call 108 and Find Hospitals cards.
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
        <img src={`${import.meta.env.BASE_URL}landing/landing-hero.webp`} alt="" width={1448} height={1086} decoding="async" data-testid="landing-hero-image" />
        <div className="gh-hero__text">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12 }}>
            <span style={{ fontWeight: 700, fontSize: 18 }}>{t('landing.brand')}</span>
            <LangSelect />
          </div>
          <h1 className="gh-display" style={{ marginTop: 22 }}>{t('landing.headline')}</h1>
          <p className="gh-muted" style={{ marginTop: 12, maxWidth: 300, fontSize: 15 }}>{t('landing.sub')}</p>
        </div>
      </section>
      <PillButton variant="red" data-testid="start" onClick={onStart}>
        {t('landing.start')}<IconArrow size={20} />
      </PillButton>
      <div className="gh-grid-2">
        <button type="button" className="gh-tile-card" data-testid="home-call-108" onClick={() => call({ kind: '108' })}>
          <span style={{ color: 'var(--gh-red)' }}><IconPhone size={26} /></span>
          <span>{t('landing.call108')}</span>
          <span className="gh-small" style={{ fontWeight: 400 }}>{t('landing.call108Sub')}</span>
        </button>
        <button type="button" className="gh-tile-card" data-testid="home-find-hospitals" onClick={onFindHospitals}>
          <span><IconHospital size={26} /></span>
          <span>{t('landing.findHospitals')}</span>
          <span className="gh-small" style={{ fontWeight: 400 }}>{t('landing.findSub')}</span>
        </button>
      </div>
      <p className="gh-small" data-testid="scene-safety">{t('landing.safety')}</p>
      {staleDays !== null && <Notice testId="stale-warning">{t('stale.warning', { n: staleDays })}</Notice>}
    </Shell>
  );
}
