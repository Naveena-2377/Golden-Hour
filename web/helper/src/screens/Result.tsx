// OWNER: M4. M4-05. Order (PRD 15): 108 button, urgency, hospital, time, reason, verification warning, then actions.
import { useEffect, useMemo, useState } from 'react';
import { triage, type ApiException, type Dir, type Pack, type PackPoint } from 'engine';
import { BigButton } from '../components/BigButton';
import { useCallSimulation } from '../components/CallSimulation';
import { HospitalCard } from '../components/HospitalCard';
import { LocationBlock } from '../components/LocationBlock';
import { Notice } from '../components/Banner';
import { MockAlert } from '../components/MockAlert';
import { Shell } from '../components/Shell';
import { UrgencyBadge } from '../components/UrgencyBadge';
import { useLang, useT, dataLang } from '../i18n';
import { buildResultView, pickSaferPoint } from '../lib/resultView';
import { track } from '../lib/track';
import type { State } from '../app/state';

const SLOW_MS = 10_000;

export function ResultScreen({ state, pack, exceptions, onBack, onKm, onChoosePoint, onHandover }: {
  state: State; pack: Pack; exceptions: ApiException[];
  onBack: () => void; onKm: () => void; onChoosePoint: (p: PackPoint) => void; onHandover: () => void;
}) {
  const t = useT(); const lang = useLang(); const call = useCallSimulation();
  const tri = triage(state.answers);
  const [now] = useState(() => new Date());                       // fixed for the life of this result
  const [slow, setSlow] = useState(false);
  const { loc } = state;
  const ready = (loc.status === 'FIXED' || loc.status === 'MANUAL') && !!loc.point && !!tri.colour;

  useEffect(() => { if (ready) return; const id = setTimeout(() => setSlow(true), SLOW_MS); return () => clearTimeout(id); }, [ready]);

  const view = useMemo(() => (ready && !loc.ambiguousWith
    ? buildResultView({ pack, exceptions, point: loc.point!, colour: tri.colour!, now }) : null),
  [ready, loc.point, loc.ambiguousWith, tri.colour, pack, exceptions, now]);

  useEffect(() => {
    if (!view) return;
    track('decision_ms', { ms: Math.round(view.decisionMs * 10) / 10 });
    track('result', { colour: view.colour, reasons: tri.reasons, reason: view.reason, plan: view.legs.map((l) => l.id), alternatives: view.alternatives.map((l) => l.id), skipped: view.skipped.map((s) => s.hospital_id) });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view]);

  const backLink = <button type="button" className="btn-link" data-testid="back" onClick={onBack} style={{ alignSelf: 'flex-start' }}>← {t('common.back')}</button>;
  const call108 = <BigButton variant="danger" big data-testid="result-call-108" onClick={() => call({ kind: '108' })}>{t('common.call_108')}</BigButton>;

  // 1. waiting for a location
  if (!ready || !tri.colour) {
    return (
      <Shell screen="RESULT">
        {backLink}{call108}
        <h1 data-testid="locating">{t('result.locating')}</h1>
        {slow && <Notice testId="slow-gps"><span>{t('result.locating_slow')}</span><br /><button type="button" className="btn-link" data-testid="enter-km" onClick={onKm}>{t('result.enter_km')}</button></Notice>}
      </Shell>
    );
  }
  // 2. could not tell which side of the road
  if (loc.ambiguousWith) {
    const a = loc.point!, b = loc.ambiguousWith;
    const pick = (p: PackPoint) => <BigButton key={p.dir} big data-testid={`side-${p.dir}`} onClick={() => onChoosePoint(p)}>{pack.corridor.dir_labels[p.dir as Dir][dataLang(lang)]}</BigButton>;
    return (
      <Shell screen="RESULT" footer={<>
        {pick(a)}{pick(b)}
        <BigButton variant="secondary" data-testid="side-unsure" onClick={() => onChoosePoint(pickSaferPoint({ pack, exceptions, colour: tri.colour!, now, p1: a, p2: b }))}>{t('common.not_sure')}</BigButton>
      </>}>
        {call108}
        <h1 data-testid="dir-ask">{t('dir.ask')}</h1>
      </Shell>
    );
  }
  if (!view) return null;

  // 3. nothing suitable: never an empty or guessed result (FR-11)
  if (view.none) {
    return (
      <Shell screen="RESULT">
        {backLink}{call108}
        <UrgencyBadge colour={view.colour} />
        <h1 data-testid="none-title">{t('result.none_title')}</h1>
        <p>{t('result.none_body')}</p>
        <LocationBlock pack={pack} point={loc.point!} coords={loc.coords} />
      </Shell>
    );
  }

  const primary = view.legs[0];
  const dateStr = (iso: string) => new Date(iso).toLocaleString(lang === 'ta' ? 'ta-IN' : 'en-IN', { dateStyle: 'medium', timeStyle: 'short' });
  return (
    <Shell screen="RESULT" footer={<>
      <a className="gh-pill gh-pill--ink gh-pill--block" data-testid="navigate" href={`https://www.google.com/maps/dir/?api=1&destination=${primary.hospital.lat},${primary.hospital.lon}`}
        target="_blank" rel="noopener noreferrer" onClick={() => track('tap_navigate', { hospital_id: primary.id })}>{t('action.navigate')}</a>
      <BigButton variant="secondary" data-testid="handover" onClick={onHandover}>{t('action.handover')}</BigButton>
    </>}>
      {backLink}
      {call108}
      {tri.reasons.includes('breathing') && <Notice testId="tell-108"><strong>{t('result.tell_108_breathing')}</strong></Notice>}
      <UrgencyBadge colour={view.colour} />

      {view.staged ? (
        <div className="stage" data-testid="staged-plan">
          {view.legs.map((l) => (
            <div key={l.id} className="stage">
              <p className="stage__label">{t(l.stage === 1 ? 'result.stage1' : 'result.stage2')}</p>
              <HospitalCard leg={l} primary={l.stage === 1} />
            </div>
          ))}
        </div>
      ) : (<><h2 className="sectionlabel">{t('result.go_to')}</h2><HospitalCard leg={primary} primary /></>)}

      <p data-testid="reason"><strong>{t('result.why')}:</strong> {t(`reason.${view.reason}`)}</p>
      {primary.hospital.phone && (
        <BigButton variant="secondary" data-testid="call-hospital" onClick={() => call({ kind: 'hospital', name: primary.hospital.name[dataLang(lang)] })}>{t('action.call_hospital')}</BigButton>
      )}
      <p className="small" data-testid="not-availability">{t('result.not_availability')}</p>

      <LocationBlock pack={pack} point={loc.point!} coords={loc.coords} />
      <MockAlert build={() => ({ case_id: state.caseId, hospital_id: primary.id, colour: view.colour, signs: state.answers.signs ?? [],
        casualties: state.answers.casualties, eta_min: view.legs.reduce((n, l) => n + l.minutes, 0), plan: view.legs.map((l) => l.id) })} />

      {view.alternatives.length > 0 && (
        <section className="stack" data-testid="alternatives">
          <h2 className="sectionlabel">{t('result.alternatives')}</h2>
          {view.alternatives.map((l) => <HospitalCard key={l.id} leg={l} />)}
        </section>
      )}
      {view.skipped.length > 0 && (
        <section className="stack" data-testid="skipped">
          <h2 className="sectionlabel">{t('result.skipped')}</h2>
          {view.skipped.map((s) => (
            <Notice key={s.hospital_id + s.capability}>{t('result.skipped_reason', { name: pack.hospitals[s.hospital_id].name[dataLang(lang)], cap: t(`cap.${s.capability}`), until: dateStr(s.until_ts) })}</Notice>
          ))}
        </section>
      )}
    </Shell>
  );
}
