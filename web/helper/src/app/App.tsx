// OWNER: M4. M4-02: state machine drives which screen is shown. Later PRs plug screens into the switch.
import { useCallback, useEffect, useReducer, useRef } from 'react';
import { snapToPoint, triage, type Answers, type PackPoint } from 'engine';
import { KmEntryScreen } from '../screens/KmEntry';
import { HandoverScreen } from '../screens/Handover';
import { ResultScreen } from '../screens/Result';
import { OffCoverageScreen } from '../screens/OffCoverage';
import { accuracyBucket, parseSim, startGps, type Fix, type GpsHandle } from '../geo/gps';
import { oppositePoint } from '../geo/kmLookup';
import { ShellCtx } from '../components/Shell';
import { QuestionScreen } from '../screens/Question';
import { track } from '../lib/track';
import { HomeScreen } from '../screens/Home';
import { LangContext, initialLang, rememberLang, type Lang } from '../i18n';
import { daysSince } from '../lib/time';
import { useData } from '../store/useData';
import { initState, reducer } from './state';

const newCaseId = () => (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(16).slice(2)}`);

export function App() {
  const { pack, exceptions } = useData();
  const [state, dispatch] = useReducer(reducer, undefined, () => initState(initialLang(), newCaseId()));
  const stateRef = useRef(state); stateRef.current = state;
  const gps = useRef<GpsHandle | null>(null);
  const chosenDir = useRef<'F' | 'R' | null>(null);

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
    } else if (r.status === 'off_coverage') { track('off_coverage'); dispatch({ type: 'LOC_STATUS', status: 'OFF_COVERAGE' }); }
    else dispatch({ type: 'LOC_STATUS', status: 'INACCURATE' });
  }, [pack]);

  const onStart = () => {
    gps.current?.stop(); chosenDir.current = null;
    dispatch({ type: 'START', now: Date.now() });
    track('session_start', { lang: state.lang });
    gps.current = startGps({
      sim: pack.demo ? parseSim(window.location.search) : null,           // simulated GPS only while the pack is a demo pack
      onFix: handleFix,
      onError: (e) => { if (e === 'denied') track('gps_denied'); dispatch({ type: 'LOC_STATUS', status: e === 'denied' ? 'DENIED' : 'INACCURATE' }); },
    });
  };
  const restart = () => { gps.current?.stop(); dispatch({ type: 'RESET', caseId: newCaseId() }); };
  useEffect(() => () => gps.current?.stop(), []);

  // Result needs a usable location: route to km entry / off-coverage instead of guessing.
  useEffect(() => {
    if (state.screen !== 'RESULT') return;
    if (state.loc.status === 'OFF_COVERAGE') dispatch({ type: 'GOTO', screen: 'OFF_COVERAGE' });
    else if (state.loc.status === 'DENIED' || state.loc.status === 'INACCURATE') dispatch({ type: 'GOTO', screen: 'KM_ENTRY' });
  }, [state.screen, state.loc.status]);

  useEffect(() => { document.documentElement.lang = state.lang; rememberLang(state.lang); }, [state.lang]);

  const age = daysSince(pack.built_at, new Date());
  const staleDays = age > pack.rules.thresholds.stale_data_days ? age : null;
  const onLang = (lang: Lang) => dispatch({ type: 'SET_LANG', lang });

  const onAnswer = (key: keyof Answers, value: Answers[keyof Answers], q: string) => {
    track('answer', { q, value: value as string | string[] });
    dispatch({ type: 'ANSWER', key, value });
  };
  const answered = Object.values(state.answers).filter((v) => v !== undefined).length;

  let body;
  switch (state.screen) {
    case 'HOME': body = <HomeScreen staleDays={staleDays} onStart={onStart} />; break;
    case 'ASKING': {
      const next = triage(state.answers).next ?? 'Q1';
      body = <QuestionScreen key={next} q={next} n={answered + 1} onAnswer={onAnswer}
        locationProblem={state.loc.status === 'DENIED' || state.loc.status === 'INACCURATE' ? state.loc.status : undefined} onKm={() => dispatch({ type: 'GOTO', screen: 'KM_ENTRY' })} onBack={() => dispatch({ type: 'BACK' })} />; break;
    }
    case 'KM_ENTRY':
      body = <KmEntryScreen pack={pack} hint={state.loc.status === 'DENIED' || state.loc.status === 'INACCURATE' ? state.loc.status : undefined}
        onBack={() => dispatch({ type: 'BACK' })} onSubmit={(p) => { chosenDir.current = p.dir; track('location_manual', { point_id: p.id }); dispatch({ type: 'LOC_MANUAL', point: p }); }} />; break;
    case 'OFF_COVERAGE': body = <OffCoverageScreen onKm={() => dispatch({ type: 'GOTO', screen: 'KM_ENTRY' })} onRestart={restart} />; break;
    case 'RESULT':
      body = <ResultScreen state={state} pack={pack} exceptions={exceptions} onBack={() => dispatch({ type: 'BACK' })} onKm={() => dispatch({ type: 'GOTO', screen: 'KM_ENTRY' })}
        onChoosePoint={(p) => { chosenDir.current = p.dir; dispatch({ type: 'CHOOSE_POINT', point: p }); }} onHandover={() => { track('handover_view'); dispatch({ type: 'GOTO', screen: 'HANDOVER' }); }} />; break;
    case 'HANDOVER': body = <HandoverScreen state={state} pack={pack} exceptions={exceptions} onBack={() => dispatch({ type: 'BACK' })} />; break;
    default: body = null;
  }
  return (
    <LangContext.Provider value={state.lang}>
      <ShellCtx.Provider value={{ onLang, onCallTap: (n, screen) => track(`tap_call_${n}`, { screen }) }}>{body}</ShellCtx.Provider>
    </LangContext.Provider>
  );
}
