// Evidence chip and the "documented, not live-verified" line used wherever a hospital is shown.
import { useT } from '../i18n';
import { Chip } from './Chip';
import type { EvidenceKey } from '../lib/evidence';

export function EvidenceChip({ kind }: { kind: EvidenceKey }) {
  const t = useT();
  if (kind === 'documented') return <Chip tone="evidence" testId="evidence-documented">{t('evidence.documented')}</Chip>;
  if (kind === 'provisional') return <Chip tone="demo" testId="evidence-provisional">{t('evidence.provisional')}</Chip>;
  if (kind === 'conflicting') return <Chip tone="evidence">{t('evidence.conflicting')}</Chip>;
  if (kind === 'demo') return <Chip tone="demo">{t('evidence.demo')}</Chip>;
  return <Chip tone="grey">{t('evidence.unknown')}</Chip>;
}
