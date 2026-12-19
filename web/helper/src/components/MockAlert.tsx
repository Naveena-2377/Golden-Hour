// Mock pre-arrival notice (workflow step 19). Always labelled MOCK. Nothing is sent to any hospital in this build.
import { useState } from 'react';
import type { MockAlertRequest } from 'engine';
import { PillButton } from './PillButton';
import { useT } from '../i18n';
import { postMockAlert } from '../lib/api';

export function MockAlert({ build }: { build: () => MockAlertRequest }) {
  const t = useT();
  const [status, setStatus] = useState<'idle' | 'busy' | 'recorded' | 'shown'>('idle');
  const send = async () => {
    setStatus('busy');
    const r = await postMockAlert(build());
    setStatus(r ? 'recorded' : 'shown');           // no server / offline: nothing is stored anywhere; the label stays honest
  };
  return (
    <section className="gh-card" data-testid="mock-alert">
      <PillButton variant="secondary" data-testid="mock-alert-btn" disabled={status === 'busy'} onClick={send}>{t('action.mock_alert')}</PillButton>
      <p className="gh-small" data-testid="mock-label"><strong>{t('result.mock_alert')}</strong>{status === 'recorded' && <> · {t('action.mock_done')}</>}</p>
      <p className="gh-small">{t('way1.mockNote')}</p>
    </section>
  );
}
