// Handover (workflow steps 16-17, 27). Three views from one structured incident state: ambulance team, driver,
// receiving clinician. Unknown is shown as unknown, never as absent. Nothing is sent to a hospital system.
import { useState } from 'react';
import { triage, type Pack } from 'engine';
import { PillButton } from '../components/PillButton';
import { Shell } from '../components/Shell';
import { LocationBlock } from '../components/LocationBlock';
import { UrgencyBadge } from '../components/UrgencyBadge';
import { Chip } from '../components/Chip';
import { useCallSimulation } from '../components/CallSimulation';
import { IconBack } from '../components/Icons';
import { dataLang, useLang, useT } from '../i18n';
import { countKey, signKeys } from '../lib/handover';
import { etaMinutes, hasSeconds, isRoadEta } from '../lib/eta';
import { formatTime } from '../lib/time';
import type { Referral } from '../lib/referral';
import type { HandoverView, WorkflowState } from '../app/workflow';
import type { State } from '../app/state';

const VIEWS: HandoverView[] = ['ambulance', 'driver', 'clinician'];
const VIEW_KEY: Record<HandoverView, string> = { ambulance: 'ho.ambulance', driver: 'ho.driver', clinician: 'ho.clinician' };
const yn = (v: string | undefined) => (v === 'yes' ? 'common.yes' : v === 'no' ? 'common.no' : 'common.not_sure');

export function HandoverScreen({ state, pack, wf, referral, onView, onEntrance, onBack, onClose, facts = {} }: {
  state: State; pack: Pack; wf: WorkflowState; referral: Referral | null; facts?: Record<string, string>;
  onView: (v: HandoverView) => void;
  /** Records the typed entrance or gate (workflow SET_ENTRANCE). Optional so the screen still renders without it. */
  onEntrance?: (text: string) => void;
  onBack: () => void; onClose: () => void;
}) {
  const t = useT(); const lang = useLang(); const call = useCallSimulation();
  const [now] = useState(() => new Date());
  const tri = triage(state.answers);
  const point = state.loc.point;
  const dest = referral?.candidates.find((c) => c.id === wf.destinationId) ?? referral?.candidates[0] ?? null;
  // The handover has no routing result in this build: a pack time is labelled as an estimate, never as a road ETA.
  // Strict rule: only a routing road estimate is shown as minutes; pack times read "ETA unavailable".
  const etaText = dest && isRoadEta({ seconds: dest.seconds, road: (dest as { road?: boolean }).road }) ? t('result.minutes', { n: etaMinutes(dest.seconds as number) }) : t('hospitals.eta');
  const a = state.answers;
  const observations = [
    { key: 'casualties', value: t(countKey(a.casualties)), known: a.casualties !== undefined && a.casualties !== 'unsure' },
    { key: 'awake', value: t(yn(a.awake)), known: a.awake === 'yes' || a.awake === 'no' },
    { key: 'breathing', value: t(yn(a.breathing)), known: a.breathing === 'yes' || a.breathing === 'no' },
    { key: 'signs', value: a.signs === undefined ? t('common.not_sure') : signKeys(tri.reasons).map((k) => t(k)).join(', ') || t('handover.none'), known: a.signs !== undefined },
    { key: 'canWalk', value: t(yn(a.canWalk)), known: a.canWalk === 'yes' || a.canWalk === 'no' },
  ];
  const uncertain = observations.filter((o) => !o.known);
  const ambStatus = wf.ambulance ? t(`way1.${wf.ambulance.status === 'on_the_way' ? 'onTheWay' : wf.ambulance.status === 'not_known' ? 'notKnown' : wf.ambulance.status}`) : t('way1.notKnown');

  let content;
  if (!point || !tri.colour) content = <p>{t('result.none_title')}</p>;
  else if (wf.handoverView === 'ambulance') {
    content = (
      <>
        <section className="gh-card" data-testid="ho-ambulance">
          <span className="gh-small">{t('ho.route')}</span>
          <span style={{ fontWeight: 700, fontSize: 18 }} data-testid="ho-eta">{dest ? `${etaText} · ${dest.hospital.name[dataLang(lang)]}` : t('ho.noDest')}</span>
          <span className="gh-small">{t('ho.patients')}: <strong data-testid="h-count">{t(countKey(a.casualties))}</strong></span>
          <span className="gh-small">{t('ho.status')}: <strong>{ambStatus}</strong></span>
          <span className="gh-small">{t('ho.time')}: {formatTime(now.getTime(), lang)}</span>
        </section>
        <LocationBlock pack={pack} point={point} coords={state.loc.coords} />
      </>
    );
  } else if (wf.handoverView === 'driver') {
    content = (
      <section className="gh-card" data-testid="ho-driver">
        <span className="gh-small">{t('ho.destination')}</span>
        <span style={{ fontWeight: 700, fontSize: 18 }}>{dest ? dest.hospital.name[dataLang(lang)] : t('ho.noDest')}</span>
        <span className="gh-small">{t('ho.route')}: <strong>{etaText}</strong></span>
        <label className="gh-small" htmlFor="ho-entrance">{t('ho.entrance')}</label>
        <input id="ho-entrance" data-testid="ho-entrance-input" type="text" maxLength={80} value={wf.entrance}
          placeholder={t('ho.entrancePlaceholder')} onChange={(e) => onEntrance?.(e.target.value)}
          style={{ font: 'inherit', padding: '10px 12px', borderRadius: 12, border: '1px solid var(--gh-line, #D0D5DD)' }} />
        <span className="gh-small" data-testid="ho-entrance-value">{t('ho.entrance')}: <strong>{wf.entrance.trim() ? wf.entrance.trim() : t('ho.notRecorded')}</strong></span>
        {dest && <PillButton variant="secondary" data-testid="ho-callback" onClick={() => call({ kind: 'hospital', name: dest.hospital.name[dataLang(lang)] })}>{t('ho.callback')}</PillButton>}
      </section>
    );
  } else {
    content = (
      <section className="gh-card" data-testid="ho-clinician">
        <h2 className="gh-card__title">{t('ho.observations')}</h2>
        <ul className="gh-check-list" data-testid="h-obs">
          {observations.map((o) => (
            <li key={o.key} data-known={o.known ? 'true' : 'false'} style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8 }}>
              <span style={{ minWidth: 92, fontWeight: 600 }}>{t(`ho.obs.${o.key}`)}</span>
              {o.known
                ? <span>{o.value} <span className="gh-small">({t('ho.reported')})</span></span>
                : <span className="gh-muted">{t('ho.unknown')}</span>}
              {(wf.revisions[o.key] ?? 0) > 0 && <Chip tone="neutral" testId={`ho-rev-${o.key}`}>{t('obs.revision', { n: wf.revisions[o.key] })}</Chip>}
            </li>
          ))}
        </ul>
        {Object.keys(facts).length > 0 && (
          <>
            <h2 className="gh-card__title" style={{ marginTop: 6 }}>{t('intake.reported')}</h2>
            <ul className="gh-check-list" data-testid="h-reported">
              {Object.entries(facts).map(([id, value]) => (
                <li key={id}>
                  <span style={{ fontWeight: 600 }}>{t(`intake.fact.${id}`)}</span>: {value === 'yes' || value === 'no' || value === 'unsure' ? t(value === 'yes' ? 'common.yes' : value === 'no' ? 'common.no' : 'common.not_sure') : t(`opt.${value}`)}
                  {id === 'head_impact' && value === 'yes' && <span className="gh-small"> · {t('intake.scanNeeded')}</span>}
                </li>
              ))}
            </ul>
          </>
        )}
        <h2 className="gh-card__title" style={{ marginTop: 6 }}>{t('ho.uncertain')}</h2>
        {uncertain.length === 0 ? <p className="gh-small">{t('ho.noUncertain')}</p> : (
          <ul className="gh-check-list" data-testid="h-uncertain">{uncertain.map((o) => <li key={o.key} className="gh-muted">– {t(`ho.obs.${o.key}`)}: {t('ho.unknown')}</li>)}</ul>
        )}
        <p className="gh-small">{t('ho.clinicianNote')}</p>
      </section>
    );
  }

  return (
    <Shell screen="HANDOVER" footer={<>
      <PillButton variant="secondary" data-testid="ho-close" onClick={onClose}>{t('ho.close')}</PillButton>
    </>}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <button type="button" className="gh-icon-button" aria-label={t('ho.back')} data-testid="back" onClick={onBack}><IconBack /></button>
        {tri.colour && <UrgencyBadge colour={tri.colour} />}
      </div>
      <h1 data-testid="ho-title">{t('ho.title')}</h1>
      <p className="gh-muted" data-testid="ho-rev">{t('ho.rev')}</p>
      <div role="tablist" aria-label={t('ho.views')} className="gh-radio-group" style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 6 }}>
        {VIEWS.map((v) => (
          <button key={v} type="button" role="tab" aria-selected={wf.handoverView === v} data-testid={`ho-tab-${v}`} className="gh-pill gh-pill--small"
            style={{ flex: 1, minWidth: 0, background: wf.handoverView === v ? 'var(--gh-ink)' : '#FFFFFF', color: wf.handoverView === v ? '#FFFFFF' : 'var(--gh-ink)', boxShadow: 'var(--gh-shadow-1)' }}
            onClick={() => onView(v)}>{t(VIEW_KEY[v])}</button>
        ))}
      </div>
      {content}
    </Shell>
  );
}
