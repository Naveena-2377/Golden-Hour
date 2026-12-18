// OWNER: M4. FR-06: outside the covered corridor. Say so, keep 108/112, never guess.
import { BigButton, BigLink } from '../components/BigButton';
import { Shell } from '../components/Shell';
import { useT } from '../i18n';

export function OffCoverageScreen({ onKm, onRestart }: { onKm: () => void; onRestart: () => void }) {
  const t = useT();
  return (
    <Shell screen="OFF_COVERAGE" footer={<>
      <BigButton variant="secondary" data-testid="enter-km" onClick={onKm}>{t('result.enter_km')}</BigButton>
      <BigButton variant="secondary" data-testid="restart" onClick={onRestart}>{t('common.back')}</BigButton>
    </>}>
      <h1 data-testid="offcoverage-title">{t('offcoverage.title')}</h1>
      <p>{t('offcoverage.body')}</p>
      <BigLink variant="danger" big href="tel:108">{t('common.call_108')}</BigLink>
      <BigLink variant="danger" big href="tel:112">{t('common.call_112')}</BigLink>
    </Shell>
  );
}
