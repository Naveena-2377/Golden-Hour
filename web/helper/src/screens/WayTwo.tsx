// Way 2 setup: the no-ambulance path. The bystander picks a hospital from the candidates (the primary one is
// preselected) and starts the live route. No EMS advice is needed on this path.
import { PillButton } from '../components/PillButton';
import { RadioRow } from '../components/RadioRow';
import { Shell } from '../components/Shell';
import { EvidenceChip } from '../components/Evidence';
import { IconBack } from '../components/Icons';
import { dataLang, useLang, useT } from '../i18n';
import { evidenceForVerification } from '../lib/evidence';
import type { LegView } from '../lib/resultView';
import type { AdvisorRole, NavBlock } from '../app/workflow';

// Advisor labels are shared with the ambulance and navigation screens.
export const ADVISOR_KEYS: Record<AdvisorRole, string> = { ems_control: 'way2.ems', professional: 'way2.professional', other: 'way2.other' };

export function WayTwoScreen({ candidates, destinationId, block, onSelect, onStart, onBack }: {
  candidates: LegView[]; destinationId: string | null; block: NavBlock | null;
  onSelect: (id: string) => void; onStart: () => void; onBack: () => void;
}) {
  const t = useT(); const lang = useLang();
  const blockText = block === 'destination' ? t('way2.blockDest') : null;
  return (
    <Shell screen="WAY2" footer={<PillButton data-testid="way2-start" disabled={block !== null} aria-describedby={blockText ? 'way2-block' : undefined} onClick={onStart}>{t('way2.start')} →</PillButton>}>
      <button type="button" className="gh-icon-button" aria-label={t('common.back')} data-testid="back" onClick={onBack} style={{ alignSelf: 'flex-start' }}><IconBack /></button>
      <h1 data-testid="way2-title">{t('way2.title')}</h1>
      <p className="gh-muted">{t('way2.sub')}</p>
      {blockText && <p id="way2-block" role="status" className="gh-notice" data-testid="nav-block" data-block={block}>{blockText}</p>}

      <section className="gh-card" aria-labelledby="dest-title" data-testid="destination-card">
        <h2 id="dest-title" className="gh-card__title">{t('way2.destTitle')}</h2>
        <p className="gh-small">{t('way2.destSub')}</p>
        <div role="radiogroup" aria-labelledby="dest-title" className="gh-radio-group">
          {candidates.map((c) => (
            <RadioRow key={c.id} testId={`dest-${c.id}`} label={c.hospital.name[dataLang(lang)]}
              sub={<EvidenceChip kind={evidenceForVerification(c.hospital.verification)} />} selected={destinationId === c.id} onSelect={() => onSelect(c.id)} />
          ))}
        </div>
      </section>
    </Shell>
  );
}
