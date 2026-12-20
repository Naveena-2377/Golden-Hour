// Live speech-to-text through the browser's own recognition engine (Web Speech API). No network calls are made by
// this module: the browser does any recognition, and the transcript stays in component state. Nothing is stored or
// sent. Language: en-IN for English, ta-IN for Tamil; Tanglish (tg) uses ta-IN.
import { useCallback, useEffect, useRef, useState } from 'react';
import type { Lang } from '../i18n';

export function speechLangFor(lang: Lang): 'en-IN' | 'ta-IN' {
  return lang === 'en' ? 'en-IN' : 'ta-IN';
}

export interface SpeechAlternative { transcript: string }
export interface SpeechResultLike { isFinal: boolean; length: number; 0: SpeechAlternative }
export interface SpeechEventLike { resultIndex: number; results: { length: number; [i: number]: SpeechResultLike } }
export interface RecognitionLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives: number;
  onresult: ((e: SpeechEventLike) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}
export type RecognitionCtor = new () => RecognitionLike;

/** window.SpeechRecognition, or the webkit-prefixed one. Null when the browser has neither. */
export function recognitionCtor(w: unknown = typeof window !== 'undefined' ? window : undefined): RecognitionCtor | null {
  const win = w as { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor } | undefined;
  return win?.SpeechRecognition ?? win?.webkitSpeechRecognition ?? null;
}

/** Text of the final results in this event (from resultIndex on). */
export function finalTextOf(e: SpeechEventLike): string {
  let out = '';
  for (let i = e.resultIndex; i < e.results.length; i++) {
    const r = e.results[i];
    if (r.isFinal) out += r[0].transcript;
  }
  return out.trim();
}

/** Text of the interim (not yet final) results in this event. */
export function interimTextOf(e: SpeechEventLike): string {
  let out = '';
  for (let i = e.resultIndex; i < e.results.length; i++) {
    const r = e.results[i];
    if (!r.isFinal) out += r[0].transcript;
  }
  return out.trim();
}

export function joinText(a: string, b: string): string {
  return [a, b].filter((s) => s.length > 0).join(' ');
}

/** Errors that mean the user or browser refused microphone or speech access. */
export function isDeniedError(code: string): boolean {
  return code === 'not-allowed' || code === 'service-not-allowed';
}

/** Errors that are normal (silence, or we stopped it) and are not shown to the user. */
export function isQuietError(code: string): boolean {
  return code === 'no-speech' || code === 'aborted';
}

export interface SpeechState {
  supported: boolean;
  listening: boolean;
  denied: boolean;
  error: string | null;
  finalText: string;
  interimText: string;
  /** Final text followed by the interim text still being recognised. */
  transcript: string;
  start(): void;
  stop(): void;
  /** Empties the transcript (for example when the question changes). Permission state is kept. */
  clear(): void;
}

export function useSpeech(lang: Lang): SpeechState {
  const supported = recognitionCtor() !== null;
  const [listening, setListening] = useState(false);
  const [denied, setDenied] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [finalText, setFinalText] = useState('');
  const [interimText, setInterimText] = useState('');
  const recRef = useRef<RecognitionLike | null>(null);
  const langRef = useRef<Lang>(lang);
  langRef.current = lang;

  const start = useCallback(() => {
    const C = recognitionCtor();
    if (!C) return;
    // A previous session whose end event has not arrived yet must not block a new one (second input).
    const stale = recRef.current;
    if (stale) { recRef.current = null; try { stale.abort(); } catch { /* already stopped */ } }
    const rec = new C();
    rec.lang = speechLangFor(langRef.current);
    rec.continuous = true;
    rec.interimResults = true;
    rec.maxAlternatives = 1;
    rec.onresult = (e) => {
      if (recRef.current !== rec) return;
      const f = finalTextOf(e);
      if (f) setFinalText((prev) => joinText(prev, f));
      setInterimText(interimTextOf(e));
    };
    rec.onerror = (e) => {
      if (recRef.current !== rec) return;
      if (isDeniedError(e.error)) setDenied(true);
      else if (!isQuietError(e.error)) setError(e.error);
    };
    rec.onend = () => {
      if (recRef.current !== rec) return;
      recRef.current = null;
      setListening(false);
      setInterimText('');
    };
    recRef.current = rec;
    setError(null);
    setDenied(false);
    try {
      rec.start();
      setListening(true);
    } catch {
      recRef.current = null;
      setError('start-failed');
    }
  }, []);

  // stop() keeps the handler wired until onend, so the last final words still arrive before the session closes.
  const stop = useCallback(() => {
    const rec = recRef.current;
    if (!rec) return;
    setListening(false);
    setInterimText('');
    try { rec.stop(); } catch { /* already stopped */ }
  }, []);

  const clear = useCallback(() => {
    setFinalText('');
    setInterimText('');
    setError(null);
  }, []);

  // A language change or unmount ends the current recognition session.
  useEffect(() => {
    return () => {
      const rec = recRef.current;
      recRef.current = null;
      if (rec) { try { rec.abort(); } catch { /* already stopped */ } }
      setListening(false);
      setInterimText('');
    };
  }, [lang]);

  return {
    supported,
    listening,
    denied,
    error,
    finalText,
    interimText,
    transcript: joinText(finalText, interimText),
    start,
    stop,
    clear,
  };
}
