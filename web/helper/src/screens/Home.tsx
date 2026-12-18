// OWNER: M4. FR-01: one dominant button that requests location AND starts the questions. FR-03: scene-safety text.
import { BigButton } from '../components/BigButton';
import { Notice } from '../components/Banner';
import { useT } from '../i18n';

export function HomeScreen({ onStart, staleDays }: { onStart: () => void; staleDays: number | null }) {
  const t = useT();
  return (
    <>
      <h1>{t('home.title')}</h1>
      <section className="card stack" aria-label="Scene safety" data-testid="scene-safety">
        <p style={{ margin: 0 }}><strong>{t('home.stay_safe')}</strong></p>
        <p style={{ margin: 0 }}>{t('home.hazard')}</p>
      </section>
      <p className="small">{t('home.sub')}</p>
      {staleDays !== null && <Notice testId="stale-warning">{t('stale.warning', { n: staleDays })}</Notice>}
      <div style={{ flex: 1 }} />
      <BigButton big data-testid="start" onClick={onStart}>{t('home.start')}</BigButton>
    </>
  );
}
