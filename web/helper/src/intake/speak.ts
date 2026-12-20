// Speaks a reply: Sarvam voice from the server when reachable, otherwise the phone's own voice.
import type { Lang } from '../i18n';
import { postSpeak } from './api';

let current: HTMLAudioElement | null = null;

export function browserSpeak(text: string, lang: Lang): void {
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) return;
  window.speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  u.lang = lang === 'en' ? 'en-IN' : 'ta-IN';
  window.speechSynthesis.speak(u);
}

export function serverLang(lang: Lang): 'en' | 'ta' | 'tanglish' { return lang === 'tg' ? 'tanglish' : lang; }

export async function speakReply(text: string, lang: Lang): Promise<void> {
  if (!text.trim()) return;
  const blob = await postSpeak(text, serverLang(lang));
  if (!blob || typeof Audio === 'undefined' || typeof URL.createObjectURL !== 'function') { browserSpeak(text, lang); return; }
  current?.pause();
  const audio = new Audio(URL.createObjectURL(blob));
  current = audio;
  try { await audio.play(); } catch { browserSpeak(text, lang); }
}
