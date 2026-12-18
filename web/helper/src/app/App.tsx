// OWNER: M4. M4-02: state machine drives which screen is shown. Later PRs plug screens into the switch.
import { useEffect, useReducer } from 'react';
import { triage, type Answers } from 'engine';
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
  const { pack } = useData();
  const [state, dispatch] = useReducer(reducer, undefined, () => initState(initialLang(), newCaseId()));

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
    case 'HOME': body = <HomeScreen staleDays={staleDays} onStart={() => dispatch({ type: 'START', now: Date.now() })} />; break;
    case 'ASKING': {
      const next = triage(state.answers).next ?? 'Q1';
      body = <QuestionScreen key={next} q={next} n={answered + 1} onAnswer={onAnswer} onBack={() => dispatch({ type: 'BACK' })} />; break;
    }
    default: body = <p>{state.screen}</p>;   // replaced by the result / location PRs
  }
  return (
    <LangContext.Provider value={state.lang}>
      <ShellCtx.Provider value={{ onLang, onCallTap: (n, screen) => track(`tap_call_${n}`, { screen }) }}>{body}</ShellCtx.Provider>
    </LangContext.Provider>
  );
}
