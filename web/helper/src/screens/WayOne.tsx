// Way 1 (workflow steps 14-15): ambulance status, each one labelled user-reported (never EMS-confirmed),
// the referral candidates, a mock pre-arrival notice, and the handover. Nothing is dispatched from here.
import type { MockAlertRequest } from 'engine';
import { RadioRow } from '../components/RadioRow';
import { PillButton } from '../components/PillButton';
import { Shell } from '../components/Shell';
import { Chip } from '../components/Chip';
import { EvidenceChip } from '../components/Evidence';
import { MockAlert } from '../components/MockAlert';
import { IconBack } from '../components/Icons';
import { dataLang, useLang, useT } from '../i18n';
import { evidenceForVerification } from '../lib/evidence';
import { etaMinutes, isRoadEta } from '../lib/eta';
import { formatTime } from '../lib/time';
import type { Referral } from '../lib/referral';
import type { AmbulanceStatus, WorkflowState } from '../app/workflow';

const STATUSES: AmbulanceStatus[] = ['requested', 'on_the_way', 'arrived', 'not_known'];
const STATUS_KEY: Record<AmbulanceStatus, string> = { requested: 'way1.requested', on_the_way: 'way1.onTheWay', arrived: 'way1.arrived', not_known: 'way1.notKnown' };

export function WayOneScreen({ wf, referral, onStatus, onSelect, onOpenHandover, onBack, onMockBuild }: {
  wf: WorkflowState; referral: Referral | null;
  onStatus: (s: AmbulanceStatus) => void; onSelect: (id: string) => void; onOpenHandover: () => void; onBack: () => void;
  onMockBuild: () => MockAlertRequest;
}) {
  const t = useT(); const lang = useLang();
  const candidates = referral?.candidates ?? [];
  return (
    <Shell screen="WAY1" footer={<PillButton data-testid="open-handover" onClick={onOpenHandover}>{t('way1.openHandover')} →</PillButton>}>
      <button type="button" className="gh-icon-button" aria-label={t('common.back')} data-testid="back" onClick={onBack} style={{ alignSelf: 'flex-start' }}><IconBack /></button>
      <h1 data-testid="way1-title">{t('way1.title')}</h1>
      <p className="gh-muted">{t('way1.sub')}</p>

      <section className="gh-card" aria-labelledby="amb-title" data-testid="ambulance-card">
        <h2 id="amb-title" className="gh-card__title">{t('way1.status')}</h2>
        <div role="radiogroup" aria-labelledby="amb-title" className="gh-radio-group">
          {STATUSES.map((s) => (
            <RadioRow key={s} testId={`amb-${s}`} label={t(STATUS_KEY[s])} selected={wf.ambulance?.status === s} onSelect={() => onStatus(s)} />
          ))}
        </div>
        {wf.ambulance && <Chip tone="neutral" testId="amb-recorded">{t('way1.source')} · {formatTime(wf.ambulance.at, lang)}</Chip>}
      </section>

      <section className="gh-stack" aria-label={t('way1.candidates')} data-testid="way1-candidates">
        <h2 className="gh-card__title">{t('way1.candidates')}</h2>
        {candidates.length === 0 && <p className="gh-small">{t('referral.none')}</p>}
        {candidates.map((c, i) => {
          const road = isRoadEta({ seconds: c.seconds, metres: c.metres });
          const selected = (wf.destinationId ?? candidates[0]?.id) === c.id;
          return (
            <button key={c.id} type="button" className="gh-list-row" aria-pressed={selected} data-testid={`way1-cand-${c.id}`} onClick={() => onSelect(c.id)}>
              <span style={{ flex: 1, minWidth: 0 }}>
                <span style={{ fontWeight: 600, display: 'block' }}>{c.hospital.name[dataLang(lang)]}</span>
                <span style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 4 }}>
                  <EvidenceChip kind={evidenceForVerification(c.hospital.verification)} />
                  {i === 0 && <Chip tone="grey">{t('referral.emergency')}</Chip>}
                </span>
              </span>
              <span style={{ textAlign: 'right', fontSize: 14 }}>
                <span style={{ display: 'block', fontWeight: 700, color: road ? 'var(--gh-red-text)' : 'var(--gh-grey-600)' }}>{road ? t('result.minutes', { n: etaMinutes(c.seconds) }) : t('hospitals.eta')}</span>
                <span className="gh-small">{t('result.km', { n: c.km })}</span>
              </span>
            </button>
          );
        })}
      </section>

      <MockAlert build={onMockBuild} />
    </Shell>
  );
}
