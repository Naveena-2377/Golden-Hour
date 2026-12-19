// Closing (workflow step 28). A reason is required. The record is kept in the audit trail and is never deleted.
import { useState } from 'react';
import { PillButton } from '../components/PillButton';
import { RadioRow } from '../components/RadioRow';
import { Shell } from '../components/Shell';
import { IconBack } from '../components/Icons';
import { useT } from '../i18n';

const REASONS = ['close.r1', 'close.r2', 'close.r3', 'close.r4'];

export function CloseScreen({ onClose, onBack }: { onClose: (reason: string) => void; onBack: () => void }) {
  const t = useT();
  const [picked, setPicked] = useState<string | null>(null);
  return (
    <Shell screen="CLOSING" footer={<PillButton data-testid="close-submit" disabled={!picked} onClick={() => picked && onClose(t(picked))}>{t('close.submit')}</PillButton>}>
      <button type="button" className="gh-icon-button" aria-label={t('ho.back')} data-testid="back" onClick={onBack} style={{ alignSelf: 'flex-start' }}><IconBack /></button>
      <h1>{t('close.title')}</h1>
      <p className="gh-muted">{t('close.sub')}</p>
      <div role="radiogroup" aria-label={t('close.title')} className="gh-radio-group">
        {REASONS.map((k) => <RadioRow key={k} tone="ink" testId={`close-${k}`} label={t(k)} selected={picked === k} onSelect={() => setPicked(k)} />)}
      </div>
    </Shell>
  );
}

export function ClosedScreen({ reason, onNew }: { reason: string; onNew: () => void }) {
  const t = useT();
  return (
    <Shell screen="CLOSED" footer={<PillButton variant="ink" data-testid="new-incident" onClick={onNew}>{t('closed.new')}</PillButton>}>
      <h1 data-testid="closed-title">{t('closed.title')}</h1>
      <p data-testid="closed-reason">{t('closed.reason', { reason })}</p>
      <p className="gh-small">{t('closed.kept')}</p>
    </Shell>
  );
}
