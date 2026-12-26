// OWNER: M4. M4-02: state machine drives which screen is shown. Later PRs plug screens into the switch.
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react';
import { snapToPoint, triage, type Answers, type PackPoint } from 'engine';
import { KmEntryScreen } from '../screens/KmEntry';
import { ResultScreen } from '../screens/Result';
import { OffCoverageScreen } from '../screens/OffCoverage';
import { accuracyBucket, parseSim, startGps, type Fix, type GpsHandle } from '../geo/gps';
import { oppositePoint } from '../geo/kmLookup';
import { CallSimulationProvider, useCallSimulation, type CallTarget } from '../components/CallSimulation';
import { LangSetContext } from '../components/LangSelect';
import { QuestionScreen } from '../screens/Question';
import { track } from '../lib/track';
import { HomeScreen } from '../screens/Home';
import { HospitalsScreen } from '../screens/Hospitals';
import { DetailsScreen } from '../screens/Details';
import { WayTwoScreen } from '../screens/WayTwo';
import { LiveNavigationScreen, type NavTarget } from '../screens/LiveNavigation';
import { initialWorkflow, likelyWay, navigationBlock, workflowReducer, type AdvisorRole, type ContactStatus, type Tab, type Way } from './workflow';
import { PillButton } from '../components/PillButton';
import { referralOf } from '../lib/referral';
import { dataLang } from '../i18n';
import { BottomNav, NavVisibleContext } from '../components/BottomNav';
import { WayOneScreen } from '../screens/WayOne';
import { HandoverScreen } from '../screens/Handover';
import { CloseScreen, ClosedScreen } from '../screens/Close';
import { ReportScreen } from '../screens/Report';
import { ProfileScreen } from '../screens/Profile';
import { LangContext, initialLang, rememberLang, type Lang } from '../i18n';
import { daysSince } from '../lib/time';
import { useData, type Data } from '../store/useData';
import { emit, startAutoFlush } from '../store/eventQueue';
import { setTrackSink } from '../lib/track';
import { Shell } from '../components/Shell';
import { BigButton } from '../components/BigButton';
import { useT } from '../i18n';
import { initState, reducer } from './state';
import { IntakeScreen } from '../intake/IntakeScreen';
import { prefetchSpeech } from '../intake/speak';
import { SERVER_MODE } from '../lib/api';

const newCaseId = () => (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(16).slice(2)}`);

function Boot({ failed }: { failed: boolean }) {
  const t = useT(); const call = useCallSimulation();
  return (
    <Shell screen="LOADING">
      {failed ? (<><h1 data-testid="pack-unavailable">{t('pack.unavailable')}</h1><BigButton variant="danger" big data-testid="boot-call-108" onClick={() => call({ kind: '108' })}>{t('common.call_108')}</BigButton><BigButton variant="danger" big data-testid="boot-call-112" onClick={() => call({ kind: '112' })}>{t('common.call_112')}</BigButton></>)
        : <p data-testid="loading">{t('common.loading')}</p>}
    </Shell>
  );
}

export function App() {
  const ds = useData();
  const [lang, setLang] = useState<Lang>(initialLang);
  const onCall = useCallback((target: CallTarget) => track(`tap_call_${target.kind}`), []);
  const body = ds.data ? <Main data={ds.data} hasPending={ds.hasPending} applyPending={ds.applyPending} lang={lang} setLang={setLang} /> : <Boot failed={ds.failed} />;
  return (
    <LangContext.Provider value={lang}>
      <LangSetContext.Provider value={setLang}>
        <CallSimulationProvider onCall={onCall}>{body}</CallSimulationProvider>
      </LangSetContext.Provider>
    </LangContext.Provider>
  );
}

function Main({ data, hasPending, applyPending, lang, setLang }: { data: Data; hasPending: boolean; applyPending: () => void; lang: Lang; setLang: (l: Lang) => void }) {
  const { pack, exceptions } = data;
  const [state, dispatch] = useReducer(reducer, undefined, () => initState(lang, newCaseId()));
  const stateRef = useRef(state); stateRef.current = state;
  const gps = useRef<GpsHandle | null>(null);
  const chosenDir = useRef<'F' | 'R' | null>(null);
  const [wf, wfDispatch] = useReducer(workflowReducer, lang, initialWorkflow);
  const [referralNow] = useState(() => new Date());
  const [facts, setFacts] = useState<Record<string, string>>({});
  const [transportHint, setTransportHint] = useState<string | null>(null);
  // With the voice intake, the page stays on the conversation until it is finished (the model says ready and the
  // engine has what it needs, or the bystander chooses to see the hospitals). Engine screens cannot pull it away.
  const [intakeDone, setIntakeDone] = useState(false);
  const t = useT();
  // Fetch the greeting's speech while the landing screen is up, so the intake greeting plays at once.
  useEffect(() => { if (SERVER_MODE) prefetchSpeech(t('intake.greetingSpoken'), lang); }, [lang]);

  const handleFix = useCallback((f: Fix) => {
    const cur = stateRef.current.loc;
    if (cur.status === 'MANUAL') return;                                    // person-entered location wins
    if (cur.status === 'FIXED' && cur.accuracy_m !== undefined && f.accuracy_m >= cur.accuracy_m) return;   // only accept better fixes
    const r = snapToPoint(pack, { lat: f.lat, lon: f.lon, accuracy_m: f.accuracy_m }, f.heading);
    if (r.status === 'fixed' && r.point) {
      let point: PackPoint = r.point; let other = r.ambiguous_direction ? oppositePoint(pack, point) : undefined;
      if (chosenDir.current && other) { if (other.dir === chosenDir.current) point = other; other = undefined; }
      if (cur.status !== 'FIXED') track('location_fixed', { point_id: point.id, accuracy_bucket: accuracyBucket(f.accuracy_m) });
      dispatch({ type: 'LOC_FIXED', point, coords: { lat: f.lat, lon: f.lon }, accuracy_m: f.accuracy_m, ambiguousWith: other });
    } else if (r.status === 'off_coverage') { track('off_coverage'); dispatch({ type: 'LOC_STATUS', status: 'OFF_COVERAGE', coords: { lat: f.lat, lon: f.lon }, accuracy_m: f.accuracy_m }); }
    else dispatch({ type: 'LOC_STATUS', status: 'INACCURATE', coords: { lat: f.lat, lon: f.lon }, accuracy_m: f.accuracy_m });
  }, [pack]);

  const startWatch = () => {
    gps.current?.stop();
    gps.current = startGps({
      sim: pack.demo ? parseSim(window.location.search) : null,           // simulated GPS only while the pack is a demo pack
      onFix: handleFix,
      onError: (e) => {
        if (e === 'timeout') return;                                       // still searching: the watch keeps running
        if (e === 'denied') track('gps_denied');
        dispatch({ type: 'LOC_STATUS', status: e === 'denied' ? 'DENIED' : 'UNAVAILABLE' });
      },
    });
  };
  const onStart = () => {
    gps.current?.stop(); chosenDir.current = null;
    dispatch({ type: 'START', now: Date.now() });
    wfDispatch({ type: 'START', incident: { id: state.caseId, createdAt: Date.now(), datasetVersion: pack.version, rulesVersion: pack.rules_version } });
    track('session_start', { lang: state.lang });
    startWatch();
  };
  // "Use my GPS": clears a manual or denied location, starts a new watch, and goes back to the screen that asked.
  const retryGps = () => {
    chosenDir.current = null;
    dispatch({ type: 'GPS_RETRY', now: Date.now() });
    dispatch({ type: 'BACK' });
    startWatch();
  };
  const restart = () => { gps.current?.stop(); dispatch({ type: 'RESET', caseId: newCaseId() }); wfDispatch({ type: 'RESET' }); setFacts({}); setIntakeDone(false); };
  useEffect(() => () => gps.current?.stop(), []);

  // Result needs a usable location: route to km entry / off-coverage instead of guessing.
  useEffect(() => {
    if (state.screen !== 'RESULT') return;
    if (SERVER_MODE && !intakeDone) return;
    if (state.loc.status === 'OFF_COVERAGE') dispatch({ type: 'GOTO', screen: 'OFF_COVERAGE' });
    else if (state.loc.status === 'DENIED' || state.loc.status === 'INACCURATE' || state.loc.status === 'UNAVAILABLE') dispatch({ type: 'GOTO', screen: 'KM_ENTRY' });
  }, [state.screen, state.loc.status]);

  const ctx = useRef({ caseId: state.caseId, packVersion: pack.version, rulesVersion: pack.rules_version });
  ctx.current = { caseId: state.caseId, packVersion: pack.version, rulesVersion: pack.rules_version };
  useEffect(() => { setTrackSink((type, payload) => { void emit(ctx.current, type, payload); }); startAutoFlush(); }, []);
  useEffect(() => { if (state.screen === 'HOME' && hasPending) applyPending(); }, [state.screen, hasPending, applyPending]);

  useEffect(() => { document.documentElement.lang = lang; rememberLang(lang); }, [lang]);

  const age = daysSince(pack.built_at, new Date());
  const staleDays = age > pack.rules.thresholds.stale_data_days ? age : null;
  const onLang = (next: Lang) => { track('lang_change', { lang: next }); setLang(next); dispatch({ type: 'SET_LANG', lang: next }); };

  // An answer or a correction. Both are a new revision of the observation (workflow step 8). A view that names an
  // older revision is stale and its change is rejected, so the answer and its revision never disagree.
  const onAnswer = (key: keyof Answers, value: Answers[keyof Answers], q: string, baseRevision?: number) => {
    const current = wf.revisions[key] ?? 0;
    if (baseRevision !== undefined && baseRevision !== current) return;
    track('answer', { q, value: value as string | string[] });
    dispatch({ type: 'ANSWER', key, value });
    wfDispatch({ type: 'OBS_SET', key, baseRevision: current });
  };
  const answered = Object.values(state.answers).filter((v) => v !== undefined).length;

  const onAssessBack = () => {
    // Back from the first question returns to the details step; it does not clear the incident.
    if (state.screen === 'ASKING' && answered === 0) wfDispatch({ type: 'BACK_TO_DETAILS' });
    else dispatch({ type: 'BACK' });
  };
  const locProblem = state.loc.status === 'DENIED' || state.loc.status === 'INACCURATE' || state.loc.status === 'UNAVAILABLE' ? state.loc.status : undefined;
  const assessment = () => {
    const engineDone = state.screen === 'RESULT' || state.screen === 'OFF_COVERAGE';
    if (SERVER_MODE && !intakeDone && (state.screen === 'HOME' || state.screen === 'ASKING' || engineDone)) {
      return <IntakeScreen answers={state.answers} facts={facts} onFacts={setFacts} onBack={onAssessBack}
        offCoverage={state.loc.status === 'OFF_COVERAGE'} onPickLandmark={() => dispatch({ type: 'GOTO', screen: 'KM_ENTRY' })}
        engineReady={engineDone} onShowResult={() => setIntakeDone(true)}
        onAnswer={(key, value) => onAnswer(key, value, 'intake')} onTransport={setTransportHint} />;
    }
    switch (state.screen) {
      case 'HOME':
      case 'ASKING': {
        // With a server configured, the bystander talks to the intake model. Without one, the tap questions below are used.
        if (SERVER_MODE) {
          return <IntakeScreen answers={state.answers} facts={facts} onFacts={setFacts} onBack={onAssessBack}
            engineReady={false} onShowResult={() => setIntakeDone(true)}
            offCoverage={state.loc.status === 'OFF_COVERAGE'} onPickLandmark={() => dispatch({ type: 'GOTO', screen: 'KM_ENTRY' })}
            onAnswer={(key, value) => onAnswer(key, value, 'intake')} onTransport={setTransportHint} />;
        }
        const next = triage(state.answers).next ?? 'Q1';
        return <QuestionScreen key={next} q={next} n={Number(next.replace(/\D/g, '')) || answered + 1} onAnswer={onAnswer} locationProblem={locProblem} answers={state.answers} revisions={wf.revisions}
          onKm={() => dispatch({ type: 'GOTO', screen: 'KM_ENTRY' })} onBack={onAssessBack} />;
      }
      case 'KM_ENTRY':
        return <KmEntryScreen pack={pack} hint={locProblem} onBack={() => dispatch({ type: 'BACK' })} onRetryGps={retryGps}
          onSubmit={(p) => { chosenDir.current = p.dir; track('location_manual', { point_id: p.id }); dispatch({ type: 'LOC_MANUAL', point: p }); }} />;
      case 'OFF_COVERAGE': return <OffCoverageScreen onKm={() => dispatch({ type: 'GOTO', screen: 'KM_ENTRY' })} onRestart={restart} />;
      case 'RESULT':
        return <ResultScreen state={state} pack={pack} exceptions={exceptions} onBack={() => dispatch({ type: 'BACK' })} onKm={() => dispatch({ type: 'GOTO', screen: 'KM_ENTRY' })}
          likely={likelyWay(transportHint)}
          onChoosePoint={(p) => { chosenDir.current = p.dir; dispatch({ type: 'CHOOSE_POINT', point: p }); }}
          onChooseWay={(w: Way) => wfDispatch({ type: 'CHOOSE_WAY', way: w })} onPick={(id) => wfDispatch({ type: 'SELECT_DESTINATION', hospitalId: id })} pickedId={wf.destinationId} />;
      default: return null;
    }
  };

  const referral = useMemo(
    () => (state.loc.ambiguousWith ? null : referralOf({ pack, exceptions, answers: state.answers, point: state.loc.point, now: referralNow })),
    [pack, exceptions, state.answers, state.loc.point, state.loc.ambiguousWith, referralNow],
  );
  // No-ambulance path: the primary hospital is preselected so the route can start with one tap.
  useEffect(() => {
    if (wf.stage !== 'way2' || wf.destinationId || !referral?.candidates[0]) return;
    wfDispatch({ type: 'SELECT_DESTINATION', hospitalId: referral.candidates[0].id });
  }, [wf.stage, wf.destinationId, referral]);

  const wayTwo = () => {
    const candidates = referral?.candidates ?? [];
    const dest = candidates.find((c) => c.id === wf.destinationId) ?? null;
    const block = navigationBlock(wf);
    if (wf.stage === 'nav' && dest) {
      const toTarget = (c: typeof candidates[number]): NavTarget => ({ id: c.id, name: c.hospital.name[dataLang(lang)], lat: c.hospital.lat, lon: c.hospital.lon, verification: c.hospital.verification });
      const origin = state.loc.coords ?? (state.loc.point ? { lat: state.loc.point.lat, lon: state.loc.point.lon } : null);
      return <LiveNavigationScreen destination={toTarget(dest)} origin={origin} advice={wf.advice}
        backups={candidates.filter((c) => c.id !== dest.id).map(toTarget)}
        onStop={() => wfDispatch({ type: 'STOP_NAV' })} onReport={() => { track('nav_report_tap'); wfDispatch({ type: 'OPEN_HANDOVER' }); }} />;
    }
    return <WayTwoScreen candidates={candidates} destinationId={wf.destinationId} block={block}
      onSelect={(id) => wfDispatch({ type: 'SELECT_DESTINATION', hospitalId: id })}
      onStart={() => wfDispatch({ type: 'START_NAV' })}
      onBack={() => wfDispatch({ type: 'BACK' })} />;
  };

  const onTab = (tab: Tab) => wfDispatch({ type: 'TAB', tab });

  let body;
  if (wf.tab === 'map') body = <HospitalsScreen pack={pack} />;
  else if (wf.tab === 'report') body = <ReportScreen wf={wf} onStart={onStart} onResume={() => onTab('home')} />;
  else if (wf.tab === 'profile') body = <ProfileScreen pack={pack} />;
  else if (wf.stage === 'landing') body = <HomeScreen staleDays={staleDays} onStart={onStart} onFindHospitals={() => onTab('map')} />;
  else if (wf.stage === 'details' && state.screen === 'KM_ENTRY') {
    // Manual location opened from the Details screen. Without this branch nothing rendered (blank page).
    body = <KmEntryScreen pack={pack} hint={locProblem} onBack={() => dispatch({ type: 'BACK' })} onRetryGps={retryGps}
      onSubmit={(p) => { chosenDir.current = p.dir; track('location_manual', { point_id: p.id }); dispatch({ type: 'LOC_MANUAL', point: p }); }} />;
  }
  else if (wf.stage === 'details') {
    body = <DetailsScreen pack={pack} loc={state.loc} contact={wf.contact} onContact={(contact: ContactStatus) => wfDispatch({ type: 'SET_CONTACT', contact })}
      onBack={restart} onChangeLocation={() => dispatch({ type: 'GOTO', screen: 'KM_ENTRY' })} onContinue={() => wfDispatch({ type: 'CONTINUE_DETAILS' })} />;
  } else if (wf.stage === 'assess') body = assessment();
  else if (wf.stage === 'way2' || wf.stage === 'nav') body = wayTwo();
  else if (wf.stage === 'way1') {
    body = <WayOneScreen wf={wf} referral={referral} state={state} facts={facts}
      onStatus={(status) => wfDispatch({ type: 'SET_AMBULANCE', status, at: Date.now() })}
      onSelect={(id) => wfDispatch({ type: 'SELECT_DESTINATION', hospitalId: id })}
      onOverride={(id, advisor) => wfDispatch({ type: 'OVERRIDE_DESTINATION', hospitalId: id, advisor, at: Date.now() })}
      onOpenHandover={() => wfDispatch({ type: 'OPEN_HANDOVER' })} onBack={() => wfDispatch({ type: 'BACK' })} />;
  }
  else if (wf.stage === 'handover') {
    body = <HandoverScreen state={state} pack={pack} wf={wf} referral={referral} facts={facts} onView={(view) => wfDispatch({ type: 'SET_HANDOVER_VIEW', view })}
      onEntrance={(text) => wfDispatch({ type: 'SET_ENTRANCE', text })}
      onBack={() => wfDispatch({ type: 'BACK' })} onClose={() => wfDispatch({ type: 'OPEN_CLOSE' })} />;
  }
  else if (wf.stage === 'closing') {
    body = <CloseScreen onBack={() => wfDispatch({ type: 'BACK' })} onClose={(reason) => wfDispatch({ type: 'CLOSE_INCIDENT', reason })} />;
  }
  else if (wf.stage === 'closed') body = <ClosedScreen reason={wf.closeReason ?? ''} onNew={restart} />;
  else body = null;
  // The other path (ambulance or no ambulance) is one tap away on the ambulance and live-navigation screens.
  if (wf.tab === 'home' && (wf.stage === 'way1' || wf.stage === 'way2')) {
    const other: Way = wf.stage === 'way1' ? 'way2' : 'way1';
    body = <>
      <div style={{ padding: '8px 16px' }}>
        <PillButton variant="secondary" data-testid="switch-way" onClick={() => wfDispatch({ type: 'SWITCH_WAY' })}>
          {t(other === 'way1' ? 'referral.way1' : 'referral.way2')}
        </PillButton>
      </div>
      {body}
    </>;
  }
  const showNav = wf.stage === 'landing' || wf.tab !== 'home';
  return (
    <LangSetContext.Provider value={onLang}>
      <NavVisibleContext.Provider value={showNav}>
        {body}
        {showNav && <BottomNav active={wf.tab} onSelect={onTab} />}
      </NavVisibleContext.Provider>
    </LangSetContext.Provider>
  );
}
