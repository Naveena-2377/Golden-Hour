// OWNER: M4. FR-24: mock pre-arrival alert. Always labelled "MOCK: not sent to any hospital".
import { useState } from 'react';
import type { Colour, MockAlertRequest } from 'engine';
import { BigButton } from './BigButton';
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
    <section className="card stack" data-testid="mock-alert">
      <BigButton variant="secondary" data-testid="mock-alert-btn" disabled={status === 'busy'} onClick={send}>{t('action.mock_alert')}</BigButton>
      <p className="small" style={{ margin: 0 }} data-testid="mock-label"><strong>{t('result.mock_alert')}</strong>{status === 'recorded' && <> · {t('action.mock_done')}</>}</p>
    </section>
  );
}
export type { Colour };
