// Way 1 (workflow steps 14-15): ambulance status, each one labelled user-reported (never EMS-confirmed),
// the referral candidates, and a handover summary the reporter can share. Nothing is sent to a hospital from here.
import { FirstAidCards } from '../intake/FirstAidCards';
import { useState } from 'react';
import { triage } from 'engine';
import { ADVISOR_KEYS } from './WayTwo';
import { RadioRow } from '../components/RadioRow';
import { PillButton } from '../components/PillButton';
import { Shell } from '../components/Shell';
import { Chip } from '../components/Chip';
import { EvidenceChip } from '../components/Evidence';
import { IconBack } from '../components/Icons';
import { dataLang, useLang, useT } from '../i18n';
import { evidenceForVerification, showsEmergencyLabel } from '../lib/evidence';
import { EtaText } from '../components/EtaText';
import { formatTime } from '../lib/time';
import { countKey, signKeys } from '../lib/handover';
import type { Referral } from '../lib/referral';
import type { State } from '../app/state';
import type { AdvisorRole, AmbulanceStatus, WorkflowState } from '../app/workflow';

const STATUSES: AmbulanceStatus[] = ['requested', 'on_the_way', 'arrived', 'not_known'];
const STATUS_KEY: Record<AmbulanceStatus, string> = { requested: 'way1.requested', on_the_way: 'way1.onTheWay', arrived: 'way1.arrived', not_known: 'way1.notKnown' };

const ADVISORS: AdvisorRole[] = ['ems_control', 'professional', 'other'];
type ShareNote = 'shared' | 'copied' | 'shown';
const NOTE_KEY: Record<ShareNote, string> = { shared: 'way1.shared', copied: 'way1.copied', shown: 'way1.shownBelow' };

export function WayOneScreen({ state, wf, referral, onStatus, onSelect, onOverride, onOpenHandover, onBack, facts = {} }: {
  facts?: Record<string, string>;
  state: State; wf: WorkflowState; referral: Referral | null;
  onStatus: (s: AmbulanceStatus) => void; onSelect: (id: string) => void;
  /** Changing a destination that was already chosen needs a recorded EMS or professional instruction (step 18). */
  onOverride: (hospitalId: string, advisor: AdvisorRole) => void;
  onOpenHandover: () => void; onBack: () => void;
}) {
  const t = useT(); const lang = useLang();
  const candidates = referral?.candidates ?? [];
  const [pending, setPending] = useState<string | null>(null);
  const [advisor, setAdvisor] = useState<AdvisorRole | null>(null);
  const [note, setNote] = useState<ShareNote | null>(null);
  const [shownText, setShownText] = useState('');
  const pick = (id: string) => {
    // The first choice is the user's own. After a destination exists, a different one needs an instruction first.
    if (wf.destinationId === null || wf.destinationId === id) { onSelect(id); setPending(null); }
    else { setPending(id); setAdvisor(null); }
  };
  const lastOverride = wf.overrides[wf.overrides.length - 1];

  // Handover summary: urgency, destination name, observations and time. No coordinates, no patient name.
  // A route ETA is included only for a road route; pack times are estimates, so none is printed here.
  const summary = (): string => {
    const tr = triage(state.answers);
    const a = state.answers;
    const dest = candidates.find((c) => c.id === wf.destinationId) ?? candidates[0] ?? null;
    const yn = (v: string | undefined) => (v === 'yes' ? t('common.yes') : v === 'no' ? t('common.no') : t('common.not_sure'));
    const known = (v: string | undefined) => v === 'yes' || v === 'no';
    const obs = [
      `${t('ho.obs.casualties')}: ${a.casualties !== undefined && a.casualties !== 'unsure' ? t(countKey(a.casualties)) : t('ho.unknown')}`,
      `${t('ho.obs.awake')}: ${known(a.awake) ? yn(a.awake) : t('ho.unknown')}`,
      `${t('ho.obs.breathing')}: ${known(a.breathing) ? yn(a.breathing) : t('ho.unknown')}`,
      `${t('ho.obs.signs')}: ${a.signs === undefined ? t('ho.unknown') : signKeys(tr.reasons).map((k) => t(k)).join(', ') || t('handover.none')}`,
      `${t('ho.obs.canWalk')}: ${known(a.canWalk) ? yn(a.canWalk) : t('ho.unknown')}`,
    ];
    return [
      t('way1.shareTitle'),
      tr.colour ? `${t('result.urgency.' + tr.colour)}` : '',
      `${t('ho.destination')}: ${dest ? dest.hospital.name[dataLang(lang)] : t('ho.noDest')}`,
      `${t('ho.status')}: ${wf.ambulance ? t(STATUS_KEY[wf.ambulance.status]) : t('way1.notKnown')}`,
      `${t('ho.observations')}:`,
      ...obs.map((o) => `- ${o}`),
      `${t('ho.time')}: ${formatTime(Date.now(), lang)}`,
    ].filter((l) => l !== '').join('\n');
  };

  const share = async () => {
    const text = summary();
    const nav = typeof navigator !== 'undefined' ? navigator : undefined;
    if (nav && typeof nav.share === 'function') {
      try { await nav.share({ title: t('way1.shareTitle'), text }); setNote('shared'); setShownText(''); return; }
      catch (e) { if ((e as { name?: string })?.name === 'AbortError') return; }   // cancelled by the user: nothing to report
    }
    if (nav?.clipboard && typeof nav.clipboard.writeText === 'function') {
      try { await nav.clipboard.writeText(text); setNote('copied'); setShownText(''); return; }
      catch { /* fall through to the selectable box */ }
    }
    setShownText(text); setNote('shown');
  };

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

      <FirstAidCards answers={state.answers} facts={facts} />
      <section className="gh-stack" aria-label={t('way1.candidates')} data-testid="way1-candidates">
        <h2 className="gh-card__title">{t('way1.candidates')}</h2>
        {candidates.length === 0 && <p className="gh-small">{t('referral.none')}</p>}
        {candidates.map((c) => {
          const selected = (wf.destinationId ?? candidates[0]?.id) === c.id;
          return (
            <button key={c.id} type="button" className="gh-list-row" aria-pressed={selected} data-testid={`way1-cand-${c.id}`} onClick={() => pick(c.id)}>
              <span style={{ flex: 1, minWidth: 0 }}>
                <span style={{ fontWeight: 600, display: 'block' }}>{c.hospital.name[dataLang(lang)]}</span>
                <span style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 4 }}>
                  <EvidenceChip kind={evidenceForVerification(c.hospital.verification)} />
                  {showsEmergencyLabel(c.hospital) && <Chip tone="grey">{t('referral.emergency')}</Chip>}
                </span>
              </span>
              <span style={{ textAlign: 'right', fontSize: 14 }}>
                <EtaText seconds={c.seconds} compact testId="way1-eta" />
                <span className="gh-small">{t('result.km', { n: c.km })}</span>
              </span>
            </button>
          );
        })}
      </section>

      {pending !== null && (
        <section className="gh-card" aria-labelledby="instr-title" data-testid="way1-instruction">
          <h2 id="instr-title" className="gh-card__title">{t('way1.instructionTitle')}</h2>
          <p className="gh-small">{t('way1.instructionHint')}</p>
          <div role="radiogroup" aria-labelledby="instr-title" className="gh-radio-group">
            {ADVISORS.map((a) => (
              <RadioRow key={a} tone="ink" testId={`instr-${a}`} label={t(ADVISOR_KEYS[a])} selected={advisor === a} onSelect={() => setAdvisor(a)} />
            ))}
          </div>
          <PillButton variant="ink" data-testid="instr-record" disabled={advisor === null}
            onClick={() => { if (advisor) { onOverride(pending, advisor); setPending(null); setAdvisor(null); } }}>{t('way1.instructionRecord')}</PillButton>
          <PillButton variant="secondary" data-testid="instr-cancel" onClick={() => { setPending(null); setAdvisor(null); }}>{t('way1.instructionCancel')}</PillButton>
        </section>
      )}

      {lastOverride && (
        <p className="gh-notice" data-testid="way1-override-record">
          {t('way1.instructionBy', { who: t(ADVISOR_KEYS[lastOverride.advisor]), time: formatTime(lastOverride.at, lang) })} {t('way1.instructionNote')}
        </p>
      )}

      <section className="gh-card" aria-label={t('way1.share')} data-testid="share-card">
        <PillButton variant="secondary" data-testid="way1-share" onClick={share}>{t('way1.share')}</PillButton>
        <p className="gh-small">{t('way1.shareNote')}</p>
        {note && <p className="gh-small" role="status" data-testid="way1-share-status">{t(NOTE_KEY[note])}</p>}
        {note === 'shown' && (
          <textarea readOnly data-testid="way1-share-text" aria-label={t('way1.share')} value={shownText} rows={12}
            onFocus={(e) => e.currentTarget.select()} style={{ width: '100%', fontSize: 14 }} />
        )}
      </section>
    </Shell>
  );
}
