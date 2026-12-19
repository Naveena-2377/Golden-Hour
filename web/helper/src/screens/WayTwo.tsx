// Way 2 setup (workflow steps 20-21). Live navigation can start only after EMS advice is recorded (who and when) and the
// destination is confirmed. Until then the start button is disabled and the missing step is written out.
import { useState } from 'react';
import { PillButton } from '../components/PillButton';
import { RadioRow } from '../components/RadioRow';
import { Shell } from '../components/Shell';
import { Chip } from '../components/Chip';
import { EvidenceChip } from '../components/Evidence';
import { IconBack } from '../components/Icons';
import { dataLang, useLang, useT } from '../i18n';
import { formatTime } from '../lib/time';
import { evidenceForVerification } from '../lib/evidence';
import type { LegView } from '../lib/resultView';
import type { Advice, AdvisorRole, NavBlock } from '../app/workflow';

export const ADVISOR_KEYS: Record<AdvisorRole, string> = { ems_control: 'way2.ems', professional: 'way2.professional', other: 'way2.other' };
const ADVISORS: AdvisorRole[] = ['ems_control', 'professional', 'other'];

export function WayTwoScreen({ candidates, advice, destinationId, confirmed, block, onRecord, onSelect, onConfirm, onStart, onBack }: {
  candidates: LegView[]; advice: Advice | null; destinationId: string | null; confirmed: boolean; block: NavBlock | null;
  onRecord: (a: AdvisorRole) => void; onSelect: (id: string) => void; onConfirm: () => void; onStart: () => void; onBack: () => void;
}) {
  const t = useT(); const lang = useLang();
  const [pending, setPending] = useState<AdvisorRole | null>(null);
  const dest = candidates.find((c) => c.id === destinationId) ?? null;
  const blockText = block === 'advice' ? t('way2.blockAdvice') : block === 'destination' ? t('way2.blockDest') : null;
  const external = dest ? `https://www.google.com/maps/dir/?api=1&destination=${dest.hospital.lat},${dest.hospital.lon}` : null;
  return (
    <Shell screen="WAY2" footer={<PillButton data-testid="way2-start" disabled={block !== null} aria-describedby={blockText ? 'way2-block' : undefined} onClick={onStart}>{t('way2.start')} →</PillButton>}>
      <button type="button" className="gh-icon-button" aria-label={t('common.back')} data-testid="back" onClick={onBack} style={{ alignSelf: 'flex-start' }}><IconBack /></button>
      <h1 data-testid="way2-title">{t('way2.title')}</h1>
      <p className="gh-muted">{t('way2.sub')}</p>
      {blockText && <p id="way2-block" role="status" className="gh-notice" data-testid="nav-block" data-block={block}>{blockText}</p>}

      <section className="gh-card" aria-labelledby="advice-title" data-testid="advice-card">
        <h2 id="advice-title" className="gh-card__title">1. {t('way2.adviceTitle')}</h2>
        <p className="gh-small">{t('way2.adviceSub')}</p>
        {advice ? (
          <Chip tone="ok" testId="advice-recorded">{t('way2.recorded', { who: t(ADVISOR_KEYS[advice.advisor]), time: formatTime(advice.at, lang) })}</Chip>
        ) : (
          <>
            <div role="radiogroup" aria-labelledby="advice-title" className="gh-radio-group">
              {ADVISORS.map((a) => (
                <RadioRow key={a} testId={`advice-${a}`} label={t(ADVISOR_KEYS[a])} selected={pending === a} onSelect={() => setPending(a)} />
              ))}
            </div>
            <PillButton variant="ink" small data-testid="advice-record" disabled={!pending} onClick={() => pending && onRecord(pending)}>{t('way2.record')}</PillButton>
          </>
        )}
      </section>

      <section className="gh-card" aria-labelledby="dest-title" data-testid="destination-card">
        <h2 id="dest-title" className="gh-card__title">2. {t('way2.destTitle')}</h2>
        <p className="gh-small">{t('way2.destSub')}</p>
        <div role="radiogroup" aria-labelledby="dest-title" className="gh-radio-group">
          {candidates.map((c) => (
            <RadioRow key={c.id} testId={`dest-${c.id}`} label={c.hospital.name[dataLang(lang)]}
              sub={<EvidenceChip kind={evidenceForVerification(c.hospital.verification)} />} selected={destinationId === c.id} onSelect={() => onSelect(c.id)} />
          ))}
        </div>
        {dest && confirmed
          ? <Chip tone="ok" testId="destination-confirmed">{t('way2.confirmed', { name: dest.hospital.name[dataLang(lang)] })}</Chip>
          : <PillButton variant="ink" small data-testid="destination-confirm" disabled={!dest} onClick={onConfirm}>{t('way2.confirm')}</PillButton>}
        {external && <a className="gh-small" data-testid="external-maps" href={external} target="_blank" rel="noopener noreferrer">{t('way2.external')}</a>}
      </section>
    </Shell>
  );
}
