// Bystander voice intake. The bystander speaks or types; the server's intake model records facts and asks at most one
// approved question. The engine (triage) still decides what it needs, so the core questions always get answered.
// Without a server, or when a turn fails, the same screen works with tap buttons only.
import { useEffect, useRef, useState } from 'react';
import { triage, type Answers } from 'engine';
import { Shell } from '../components/Shell';
import { PillButton } from '../components/PillButton';
import { BigButton } from '../components/BigButton';
import { Notice } from '../components/Banner';
import { TileGrid } from '../components/TileGrid';
import { useCallSimulation } from '../components/CallSimulation';
import { useLang, useT, type Lang } from '../i18n';
import { useSpeech } from '../voice/speech';
import { ENGINE_FIELDS, ENGINE_KEY_FOR_Q, INTAKE_PLAN } from './plan';
import { engineUpdates, knownFor, mergeSigns, situationFacts, type Extracted } from './mapping';
import { postTranscribe, postTurn } from './api';
import { PcmRecorder } from './pcm';
import { serverLang, speakReply, stopSpeech, unlockSpeech } from './speak';

interface Msg { role: 'bot' | 'me'; text: string }
interface Option { value: string; label: string }

// The existing copy keys for the engine's core questions (q1.title ... q5.title).
const CORE_TITLE_KEY: Record<string, string> = { casualties: 'q1', awake: 'q2', breathing: 'q3', signs: 'q4', canWalk: 'q5' };

const CORE_OPTIONS: Record<string, string[]> = {
  casualties: ['one', 'two', 'three_plus', 'unsure'], awake: ['yes', 'no', 'unsure'],
  breathing: ['yes', 'no', 'unsure'], canWalk: ['yes', 'no', 'unsure'],
};

/** The engine's next core question, or null when triage needs nothing more. */
function coreQuestion(answers: Answers): keyof Answers | null {
  const next = triage(answers).next;
  return next ? ENGINE_KEY_FOR_Q[next] : null;
}

export function IntakeScreen({ answers, onAnswer, onFacts, onBack, facts, offCoverage = false, onPickLandmark, onTransport, engineReady = false, onShowResult }: {
  answers: Answers; facts: Record<string, string>;
  onAnswer: (key: keyof Answers, value: Answers[keyof Answers]) => void;
  onFacts: (facts: Record<string, string>) => void;
  onBack: () => void;
  offCoverage?: boolean; onPickLandmark?: () => void;
  /** Only when the bystander said it: "ambulance", "self" or "unsure". The app never asks it. */
  onTransport?: (value: string) => void;
  /** The engine has the answers it needs (Red or complete). The page moves on once the model is also ready. */
  engineReady?: boolean; onShowResult?: () => void;
}) {
  const t = useT(); const lang = useLang(); const call = useCallSimulation();
  const speech = useSpeech(lang);
  const [messages, setMessages] = useState<Msg[]>(() => [{ role: 'bot', text: t('intake.greeting') }]);
  const [modelQ, setModelQ] = useState<{ id: string; options: string[] } | null>(null);
  const [urgent, setUrgent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [offline, setOffline] = useState(false);
  const [micOn, setMicOn] = useState(false);
  const [text, setText] = useState('');
  const [picked, setPicked] = useState<string[]>([]);
  const [speakOn, setSpeakOn] = useState(true);
  const [notHeard, setNotHeard] = useState(false);
  const [modelReady, setModelReady] = useState(false);
  const recRef = useRef<PcmRecorder | null>(null);
  const segmentsRef = useRef<Promise<string | null>[]>([]);
  const historyRef = useRef<{ role: string; text: string }[]>([]);
  const answersRef = useRef(answers); answersRef.current = answers;
  const factsRef = useRef(facts); factsRef.current = facts;
  const transcriptRef = useRef(''); transcriptRef.current = speech.transcript;
  const lastBot = [...messages].reverse().find((m) => m.role === 'bot')?.text ?? '';

  // The greeting is spoken in a line the voice reads well (English for Tanglish); the screen still shows the Tanglish text.
  useEffect(() => { if (speakOn) void speakReply(t('intake.greetingSpoken'), lang); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, []);

  // Unlock audio on the first tap or key, so a phone lets the reply play after an await.
  useEffect(() => {
    const unlock = () => {
      unlockSpeech();
      window.removeEventListener('pointerdown', unlock, true);
      window.removeEventListener('keydown', unlock, true);
    };
    window.addEventListener('pointerdown', unlock, true);
    window.addEventListener('keydown', unlock, true);
    return () => {
      window.removeEventListener('pointerdown', unlock, true);
      window.removeEventListener('keydown', unlock, true);
    };
  }, []);

  // A language change or leaving the screen stops the current speech.
  useEffect(() => () => stopSpeech(), [lang]);

  const core = coreQuestion(answers);
  // The question on screen: an engine question first (triage cannot finish without it), then the model's question.
  // The server's question comes first (it matches the reply on screen). When the server asks nothing, the engine's
  // core question is shown if triage still needs it.
  const current: { kind: 'core' | 'model'; id: string; options: string[] } | null =
    modelQ && modelQ.id !== 'signs' ? { kind: 'model', id: modelQ.id, options: modelQ.options }
      : modelQ?.id === 'signs' ? { kind: 'model', id: 'signs', options: [] }
      : core ? { kind: 'core', id: core, options: core === 'signs' ? [] : (CORE_OPTIONS[core] ?? []) } : null;

  const label = (value: string): string => {
    if (value === 'yes') return t('common.yes');
    if (value === 'no') return t('common.no');
    if (value === 'unsure') return t('common.not_sure');
    if (value === 'one') return t('q1.one');
    if (value === 'two') return t('q1.two');
    if (value === 'three_plus') return t('q1.three_plus');
    return t(`opt.${value}`);
  };

  const speakIfOn = (text: string, spokenAs?: Lang) => { if (speakOn) void speakReply(text, spokenAs ?? lang); };

  // One turn: the bystander's words (or a tapped answer) go to the server; the reply, facts and next question come back.
  const sendTurn = async (words: string, override?: { key: keyof Answers; value: Answers[keyof Answers] }) => {
    const clean = words.trim();
    if (!clean || busy) return;
    stopSpeech();
    setMessages((m) => [...m, { role: 'me', text: clean }]);
    historyRef.current.push({ role: 'bystander', text: clean });
    setBusy(true);
    const base = override ? { ...answersRef.current, [override.key]: override.value } as Answers : answersRef.current;
    const res = await postTurn({
      transcript: clean, language: serverLang(lang), known: knownFor(base, factsRef.current), history: historyRef.current.slice(-12),
    });
    setBusy(false);
    if (!res) {
      setOffline(true);
      setModelQ(null);
      setMessages((m) => [...m, { role: 'bot', text: t('intake.offline') }]);
      return;
    }
    setOffline(false);
    for (const u of engineUpdates(res.extracted as Extracted[])) onAnswer(u.key, u.value as never);
    for (const e of res.extracted as Extracted[]) if (e.id === 'transport') onTransport?.(e.value);
    if (res.signs.length) onAnswer('signs', mergeSigns(answersRef.current.signs, res.signs) as never);
    const newFacts = situationFacts(res.extracted as Extracted[]);
    if (Object.keys(newFacts).length) {
      const merged = { ...factsRef.current, ...newFacts };
      factsRef.current = merged;
      onFacts(merged);
    }
    setModelQ(res.next_question && res.next_question !== 'transport' ? { id: res.next_question, options: res.options } : null);
    setUrgent(res.urgent_108);
    setModelReady(res.ready_for_hospitals);
    setMessages((m) => [...m, ...(res.understood ? [{ role: 'bot' as const, text: `${t('intake.understood')} ${res.understood}` }] : []), { role: 'bot', text: res.reply }]);
    historyRef.current.push({ role: 'assistant', text: res.reply });
    // spoken_ta is Tamil script, so the voice must use the Tamil language, not Tanglish.
    speakIfOn(res.spoken_ta || res.reply, res.spoken_ta ? 'ta' : lang);
  };

  // Both the model and the engine must be ready before the page moves on.
  useEffect(() => { if (engineReady && modelReady) { stopSpeech(); onShowResult?.(); } /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [engineReady, modelReady]);

  const choose = (value: string) => {
    if (!current) return;
    const qtext = current.kind === 'core' ? t(`${CORE_TITLE_KEY[current.id]}.title`) : lastBot;
    // An engine question (casualties, awake, breathing, canWalk) asked by the model is answered the same way as a core one:
    // the tapped value is kept for the engine and sent to the server as a known fact, so the model moves on.
    const engineKey = ENGINE_FIELDS.find((k) => k === current.id);
    if (engineKey) {
      onAnswer(engineKey, value as never);                 // a tapped engine answer is kept even if the server is down
      void sendTurn(`${qtext}: ${label(value)}`, { key: engineKey, value: value as never });
    } else {
      void sendTurn(`${qtext} ${label(value)}`);
    }
  };

  const confirmSigns = () => {
    const chosen = picked.filter((id) => id !== 'none');
    const value = chosen.length ? chosen : [];
    onAnswer('signs', value as never);
    setPicked([]);
    void sendTurn(chosen.length ? chosen.map((id) => `${id} ${INTAKE_PLAN.tiles[id]}`).join('; ') : t('q4.none'), { key: 'signs', value: value as never });
  };

  // Mic: live text from the browser for instant feedback; the server's speech model gives the final text when reachable.
  const toggleMic = async () => {
    if (!recRef.current && !speech.listening) {
      stopSpeech();
      // Each segment (about 20 s, cut at a pause) is sent while the bystander is still speaking, so a long
      // description is mostly transcribed before they release the mic.
      const segments: Promise<string | null>[] = [];
      segmentsRef.current = segments;
      try {
        const rec = new PcmRecorder();
        rec.onSegment = (pcm) => { segments.push(postTranscribe(pcm, serverLang(lang))); };
        recRef.current = rec;
        await rec.start();
      } catch { recRef.current = null; }
      speech.clear();
      speech.start();
      setMicOn(true);
      return;
    }
    const rec = recRef.current; recRef.current = null;
    speech.stop();
    setMicOn(false);
    setBusy(true);
    const tail = rec ? await rec.stop() : null;
    const segments = segmentsRef.current; segmentsRef.current = [];
    if (tail && tail.byteLength > 0) segments.push(postTranscribe(tail, serverLang(lang)));
    const parts = await Promise.all(segments);
    setBusy(false);
    // Any failed segment makes the server text incomplete: then the browser's words are used instead.
    const serverText = parts.length && parts.every((p) => p !== null) ? parts.map((p) => (p ?? '').trim()).filter(Boolean).join(' ') : null;
    // An empty server transcript is a result too: fall back to the browser's words, and say so if there are none.
    const finalText = (serverText || transcriptRef.current || '').trim();
    if (finalText) { setNotHeard(false); void sendTurn(finalText); }
    else setNotHeard(true);
  };

  const sendTyped = () => { const v = text; setText(''); stopSpeech(); void sendTurn(v); };
  const leave = (next: () => void) => { stopSpeech(); next(); };
  const micStatus = micOn ? t('intake.listening') : busy ? t('intake.working') : t('intake.tapMic');
  const isSigns = current?.id === 'signs';

  return (
    <Shell screen="ASKING" footer={<PillButton variant="secondary" data-testid="back-bottom" onClick={() => leave(onBack)}>{t('voice.back')}</PillButton>}>
      <div style={{ display: 'grid', gridTemplateColumns: '44px 1fr 44px', alignItems: 'center' }}>
        <button type="button" className="gh-icon-button" aria-label={t('voice.back')} data-testid="back" onClick={() => leave(onBack)}>‹</button>
        <h1 style={{ textAlign: 'center', fontSize: 20 }} data-testid="intake-title">{t('intake.title')}</h1>
        <span />
      </div>

      {urgent && (
        <Notice testId="intake-108">
          <strong>{t('intake.call108now')}</strong>
          <BigButton variant="danger" big data-testid="intake-call-108" onClick={() => call({ kind: '108' })}>{t('common.call_108')}</BigButton>
        </Notice>
      )}
      {offCoverage && (
        <Notice testId="intake-off-coverage">
          <strong>{t('offcoverage.title')}</strong>
          {onPickLandmark && <BigButton variant="secondary" data-testid="intake-pick-landmark" onClick={onPickLandmark}>{t('offcoverage.pick')}</BigButton>}
        </Notice>
      )}
      {offline && <Notice testId="intake-offline">{t('intake.offline')}</Notice>}
      {notHeard && <Notice testId="intake-not-heard">{t('intake.notHeard')}</Notice>}

      <div className="gh-stack" style={{ alignItems: 'center' }}>
        <button type="button" data-testid="intake-mic" aria-pressed={micOn} aria-label={micStatus} onClick={() => void toggleMic()}
          disabled={busy}
          style={{ width: 96, height: 96, borderRadius: '50%', border: 0, background: micOn ? '#B00020' : 'var(--gh-red, #D7263D)', color: '#fff', fontSize: 34, cursor: 'pointer' }}>
          {micOn ? '■' : '🎙'}
        </button>
        <p className="gh-small" data-testid="intake-mic-status">{micStatus}</p>
        {busy && (
          <div className="gh-processing" role="status" data-testid="intake-processing">
            <span className="gh-spinner" aria-hidden="true" />
            <span>{t('intake.working')}</span>
          </div>
        )}
      </div>

      <section className="gh-card" aria-label={t('intake.conversation')} data-testid="intake-messages" aria-live="polite" style={{ maxHeight: 220, overflowY: 'auto' }}>
        {messages.slice(-10).map((m, i) => (
          <p key={i} style={{ margin: '4px 0', textAlign: m.role === 'me' ? 'right' : 'left', fontWeight: m.role === 'bot' ? 600 : 400 }}>
            {m.text}
          </p>
        ))}
      </section>

      {current && (
        <section className="gh-stack" aria-label={t('voice.answer')} data-testid="intake-question">
          <h2 style={{ fontSize: 20 }} data-testid="question-title">
            {current.kind === 'core' ? t(`${CORE_TITLE_KEY[current.id]}.title`) : lastBot}
          </h2>
          {isSigns ? (
            <>
              <TileGrid selected={picked} onToggle={(id) => setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id]))} />
              <PillButton data-testid="q4-continue" disabled={picked.length === 0} onClick={confirmSigns}>{t('common.continue')}</PillButton>
              <PillButton variant="secondary" data-testid="q4-none" onClick={() => { setPicked([]); onAnswer('signs', [] as never); void sendTurn(t('q4.none'), { key: 'signs', value: [] as never }); }}>{t('q4.none')}</PillButton>
            </>
          ) : (
            current.options.map((v) => (
              <PillButton key={v} variant="secondary" data-testid={`answer-${v}`} disabled={busy} onClick={() => choose(v)}>{label(v)}</PillButton>
            ))
          )}
        </section>
      )}
      {!current && !busy && (
        <p className="gh-small" data-testid="intake-waiting">{t('intake.waiting')}</p>
      )}

      {engineReady && (
        <PillButton variant="secondary" data-testid="intake-show-result" onClick={() => leave(() => onShowResult?.())}>{t('intake.seeHospitals')}</PillButton>
      )}

      <form className="gh-stack" onSubmit={(e) => { e.preventDefault(); sendTyped(); }}>
        <input className="field" data-testid="intake-text" aria-label={t('intake.typeHere')} placeholder={t('intake.typeHere')} value={text}
          onChange={(e) => setText(e.target.value)} disabled={busy} />
        <PillButton variant="secondary" data-testid="intake-send" disabled={busy || !text.trim()} onClick={sendTyped}>{t('intake.send')}</PillButton>
      </form>

      <label className="gh-small" style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
        <input type="checkbox" data-testid="intake-speak" checked={speakOn} onChange={(e) => { setSpeakOn(e.target.checked); if (!e.target.checked) stopSpeech(); }} />
        {t('intake.speakReplies')}
      </label>
    </Shell>
  );
}
