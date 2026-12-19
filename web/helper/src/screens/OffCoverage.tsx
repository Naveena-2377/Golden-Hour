// OWNER: M4. FR-06: outside the covered corridor. Say so, keep 108/112, never guess.
import { BigButton } from '../components/BigButton';
import { useCallSimulation } from '../components/CallSimulation';
import { Shell } from '../components/Shell';
import { useT } from '../i18n';

export function OffCoverageScreen({ onKm, onRestart }: { onKm: () => void; onRestart: () => void }) {
  const t = useT(); const call = useCallSimulation();
  return (
    <Shell screen="OFF_COVERAGE" footer={<>
      <BigButton variant="secondary" data-testid="enter-km" onClick={onKm}>{t('result.enter_km')}</BigButton>
      <BigButton variant="secondary" data-testid="restart" onClick={onRestart}>{t('common.back')}</BigButton>
    </>}>
      <h1 data-testid="offcoverage-title">{t('offcoverage.title')}</h1>
      <p>{t('offcoverage.body')}</p>
      <BigButton variant="danger" big data-testid="call-108-screen" onClick={() => call({ kind: '108' })}>{t('common.call_108')}</BigButton>
      <BigButton variant="danger" big data-testid="call-112-screen" onClick={() => call({ kind: '112' })}>{t('common.call_112')}</BigButton>
    </Shell>
  );
}
