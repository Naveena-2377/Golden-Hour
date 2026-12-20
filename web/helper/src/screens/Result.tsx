// Recommended care (spec screen 4). Order: title, urgency, hospital (Recommended badge only for candidates_found),
// why this hospital (documented items only), other hospitals, transport choice, Call 108 (Emergency).
// Hospital claims are shown only when the source documents them; claims the pack does not hold read "Not in source data".
import { useEffect, useMemo, useState } from 'react';
import { triage, type ApiException, type Dir, type Pack, type PackPoint } from 'engine';
import { BigButton } from '../components/BigButton';
import { HospitalCard } from '../components/HospitalCard';
import { LocationBlock } from '../components/LocationBlock';
import { Notice } from '../components/Banner';
import { UrgencyBadge } from '../components/UrgencyBadge';
import { PillButton } from '../components/PillButton';
import { Shell } from '../components/Shell';
import { Chip } from '../components/Chip';
import { useCallSimulation } from '../components/CallSimulation';
import { IconBack, IconCheck, IconChevron, IconAmbulance, IconNavigate } from '../components/Icons';
import { dataLang, useLang, useT } from '../i18n';
import { plainDirKey } from '../geo/kmLookup';
import { buildResultView, pickSaferPoint, type LegView } from '../lib/resultView';
import { CLAIMS, documentedFacts } from '../lib/evidence';
import { EtaText } from '../components/EtaText';
import { track } from '../lib/track';
import type { State } from '../app/state';
import type { Way } from '../app/workflow';

const SLOW_MS = 10_000;

export function ResultScreen({ state, pack, exceptions, onBack, onKm, onChoosePoint, onChooseWay, onPick, pickedId, likely = 'way1' }: {
  likely?: Way;
  state: State; pack: Pack; exceptions: ApiException[];
  onBack: () => void; onKm: () => void; onChoosePoint: (p: PackPoint) => void;
  onChooseWay: (w: Way) => void; onPick: (hospitalId: string) => void; pickedId: string | null;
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

  const backButton = <button type="button" className="gh-icon-button" aria-label={t('common.back')} data-testid="back" onClick={onBack} style={{ alignSelf: 'flex-start' }}><IconBack /></button>;
  const call108 = <BigButton variant="danger" big data-testid="result-call-108" onClick={() => call({ kind: '108' })}>{t('nav.call108')}</BigButton>;

  // 1. waiting for a location
  if (!ready || !tri.colour) {
    return (
      <Shell screen="RESULT" footer={call108}>
        {backButton}
        <h1 data-testid="locating">{t('result.locating')}</h1>
        {slow && <Notice testId="slow-gps"><span>{t('result.locating_slow')}</span><br /><button type="button" className="gh-link-button" data-testid="enter-km" onClick={onKm}>{t('result.enter_km')}</button></Notice>}
      </Shell>
    );
  }
  // 2. could not tell which side of the road
  if (loc.ambiguousWith) {
    const a = loc.point!, b = loc.ambiguousWith;
    const pick = (p: PackPoint) => <PillButton key={p.dir} variant="secondary" data-testid={`side-${p.dir}`} onClick={() => onChoosePoint(p)}>{t(plainDirKey(p.dir as Dir))}</PillButton>;
    return (
      <Shell screen="RESULT" footer={<>
        {pick(a)}{pick(b)}
        <PillButton variant="ink" data-testid="side-unsure" onClick={() => onChoosePoint(pickSaferPoint({ pack, exceptions, colour: tri.colour!, now, p1: a, p2: b }))}>{t('common.not_sure')}</PillButton>
      </>}>
        {backButton}
        <h1 data-testid="dir-ask">{t('side.ask')}</h1>
        <p className="gh-small">{t('side.why')}</p>
      </Shell>
    );
  }
  if (!view) return null;

  // 3. nothing suitable: never an empty or guessed result (FR-11)
  if (view.none) {
    return (
      <Shell screen="RESULT" footer={call108}>
        {backButton}
        <UrgencyBadge colour={view.colour} />
        <h1 data-testid="none-title">{t('result.none_title')}</h1>
        <p data-testid="none-body">{t('referral.none')}</p>
        <LocationBlock pack={pack} point={loc.point!} coords={loc.coords} />
      </Shell>
    );
  }

  // 4. candidates found: Recommended badge only for the primary candidate of a candidates_found result
  const primary = view.legs[0];
  const chosen = [...view.legs, ...view.alternatives].find((l) => l.id === pickedId) ?? primary;
  const others = view.alternatives;
  const h = primary.hospital;
  const facts = documentedFacts(h);

  return (
    <Shell screen="RESULT" footer={call108}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        {backButton}
        <div data-testid="result-colour"><UrgencyBadge colour={view.colour} /></div>
      </div>
      {tri.reasons.includes('breathing') && <Notice testId="tell-108"><strong>{t('result.tell_108_breathing')}</strong></Notice>}
      <div className="gh-stack" style={{ gap: 4 }}>
        <h1 data-testid="recommended-title">{t('referral.title')}</h1>
        <p className="gh-muted" style={{ fontSize: 15 }}>{t('referral.sub')}</p>
      </div>

      {view.staged ? (
        <div className="gh-stack" data-testid="staged-plan">
          {view.legs.map((l) => (
            <div key={l.id} className="gh-stack">
              <p className="gh-small" style={{ fontWeight: 700 }}>{t(l.stage === 1 ? 'result.stage1' : 'result.stage2')}</p>
              <HospitalCard leg={l} primary={l.stage === 1} recommended={l.stage === 1} />
            </div>
          ))}
        </div>
      ) : (
        <HospitalCard leg={primary} primary recommended />
      )}

      <section className="gh-why" data-testid="why" aria-label={t('referral.why')}>
        <h2 className="gh-card__title" style={{ fontSize: 15 }}>{t('referral.why')}</h2>
        <ul className="gh-check-list">
          {facts.map((k) => (
            <li key={k} data-documented="true"><span style={{ color: 'var(--gh-green)' }}><IconCheck size={16} /></span><span>{t(k, { n: h.level })} <span className="gh-small">({t('evidence.documented')}, {t('evidence.notLive')})</span></span></li>
          ))}
          {CLAIMS.map((c) => (
            <li key={c.key} data-claim={c.key} className="gh-muted"><span aria-hidden="true">–</span><span>{t(c.labelKey)}: <strong>{t('result.not_in_source')}</strong></span></li>
          ))}
        </ul>
        <p className="gh-small" data-testid="reason"><strong>{t('referral.engineRule')}:</strong> {t(`reason.${view.reason}`)}</p>
      </section>

      {others.length > 0 && (
        <section className="gh-stack" data-testid="alternatives" aria-label={t('referral.others')}>
          <h2 className="gh-card__title">{t('referral.others')}</h2>
          {others.map((l) => <AltRow key={l.id} leg={l} selected={chosen.id === l.id} onPick={() => onPick(l.id)} />)}
        </section>
      )}

      {view.skipped.length > 0 && (
        <section className="gh-stack" data-testid="skipped">
          <h2 className="gh-card__title">{t('referral.excluded')}</h2>
          {view.skipped.map((s) => (
            <Notice key={s.hospital_id + s.capability}>{t('result.skipped_reason', { name: pack.hospitals[s.hospital_id].name[dataLang(lang)], cap: t(`cap.${s.capability}`), until: new Date(s.until_ts).toLocaleString(lang === 'ta' ? 'ta-IN' : 'en-IN', { dateStyle: 'medium', timeStyle: 'short' }) })}</Notice>
          ))}
        </section>
      )}

      <section className="gh-stack" aria-label={t('referral.way1')}>
        {/* Both final outputs are listed; the likely one (from what the bystander said) comes first. */}
        {(likely === 'way2' ? ['way2', 'way1'] : ['way1', 'way2']).map((w) => w === 'way1' ? (
          <button key="way1" type="button" className="gh-list-row" data-testid="choose-way1" onClick={() => onChooseWay('way1')}>
            <IconAmbulance size={24} />
            <span style={{ flex: 1 }}><span style={{ fontWeight: 600, display: 'block' }}>{t('referral.way1')}</span><span className="gh-small">{t('referral.way1Sub')}</span></span>
            <IconChevron size={20} />
          </button>
        ) : (
          <button key="way2" type="button" className="gh-list-row" data-testid="choose-way2" onClick={() => onChooseWay('way2')}>
            <IconNavigate size={24} />
            <span style={{ flex: 1 }}><span style={{ fontWeight: 600, display: 'block' }}>{t('referral.way2')}</span><span className="gh-small">{t('referral.way2Sub')}</span></span>
            <IconChevron size={20} />
          </button>
        ))}
      </section>

      <LocationBlock pack={pack} point={loc.point!} coords={loc.coords} />
      <p className="gh-small" data-testid="not-availability">{t('result.not_availability')}</p>
    </Shell>
  );
}

function AltRow({ leg, selected, onPick }: { leg: LegView; selected: boolean; onPick: () => void }) {
  const t = useT(); const lang = useLang();
  return (
    <button type="button" className="gh-list-row" data-testid={`alt-${leg.id}`} data-hospital={leg.id} aria-pressed={selected} onClick={onPick}>
      <span style={{ flex: 1, minWidth: 0 }}>
        <span style={{ fontWeight: 600, display: 'block' }}>{leg.hospital.name[dataLang(lang)]}</span>
        <span className="gh-small">{t('hospitals.level', { n: leg.hospital.level })} · {t('evidence.documented')}</span>
      </span>
      <span style={{ textAlign: 'right', fontSize: 14 }}>
        <EtaText seconds={leg.seconds} compact testId="alt-eta" />
        <span className="gh-small">{t('result.km', { n: leg.km })}</span>
      </span>
      {selected ? <Chip tone="ok">{t('referral.selected')}</Chip> : <IconChevron size={20} />}
    </button>
  );
}
