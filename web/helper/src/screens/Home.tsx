// Landing (spec screen 1): navy hero with the owner-approved illustration (DESIGN_SPEC section 0), red start pill,
// Call 108 and Find Hospitals cards, and a link to the Gap Map dashboard served on the same origin at /gaps/.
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
      <section className="gh-hero gh-hero--art" aria-label={t('landing.brand')} data-testid="landing-hero">
        <img className="gh-hero__art" src={`${import.meta.env.BASE_URL}art/hero-scene.png`} alt="" aria-hidden="true" />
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
        <button type="button" className="gh-tile-card gh-tile-card--rose" data-testid="home-call-108" onClick={() => call({ kind: '108' })}>
          <span className="gh-tile-card__icon" style={{ color: 'var(--gh-red)' }}><IconPhone size={26} /></span>
          <span className="gh-tile-card__title">{t('landing.call108')}</span>
          <span className="gh-small">{t('landing.call108Sub')}</span>
        </button>
        <button type="button" className="gh-tile-card gh-tile-card--blue" data-testid="home-find-hospitals" onClick={onFindHospitals}>
          <span className="gh-tile-card__icon"><IconHospital size={26} /></span>
          <span className="gh-tile-card__title">{t('landing.findHospitals')}</span>
          <span className="gh-small">{t('landing.findSub')}</span>
        </button>
      </div>
      <a className="gh-gapcard" href="/gaps/" data-testid="home-gap-map">
        <span className="gh-gapcard__icon" aria-hidden="true">
          <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="2" strokeLinecap="round"><path d="M4 20V10M10 20V4M16 20v-7M22 20H2" /></svg>
        </span>
        <span className="gh-gapcard__text">
          <span className="gh-gapcard__title">{t('landing.gapMap')}</span>
          <span className="gh-gapcard__sub">{t('landing.gapMapSub')}</span>
        </span>
        <IconArrow size={20} />
      </a>
      <p className="gh-small" data-testid="scene-safety">{t('landing.safety')}</p>
      {staleDays !== null && <Notice testId="stale-warning">{t('stale.warning', { n: staleDays })}</Notice>}
    </Shell>
  );
}
