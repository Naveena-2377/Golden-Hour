// OWNER: M4. Strings: v2 keys (i18n/v2.ts) first, then config/i18n (M1). Falls back to English, then to the key.
import { createContext, useContext } from 'react';
import en from '../../../../config/i18n/en.json';
import ta from '../../../../config/i18n/ta.json';
import { V2, type V2Lang } from './v2';

export type Lang = V2Lang;
const legacy: Record<Lang, Record<string, string>> = { en, ta, tg: en };   // Tanglish has no legacy copy yet: English is shown

export function translate(lang: Lang, key: string, vars?: Record<string, string | number>): string {
  const v2 = V2[lang]?.[key] ?? V2.en[key];
  let s = v2 ?? (legacy[lang]?.[key] || en[key as keyof typeof en] || key);
  if (vars) for (const [k, v] of Object.entries(vars)) s = s.split(`{${k}}`).join(String(v));
  return s;
}
export const LangContext = createContext<Lang>('en');
export function useT() {
  const lang = useContext(LangContext);
  return (key: string, vars?: Record<string, string | number>) => translate(lang, key, vars);
}
export function useLang(): Lang { return useContext(LangContext); }
export function isLang(s: unknown): s is Lang { return s === 'en' || s === 'ta' || s === 'tg'; }
export function initialLang(): Lang {
  try { const s = localStorage.getItem('gh.lang'); if (isLang(s)) return s; } catch { /* storage may be blocked */ }
  return typeof navigator !== 'undefined' && navigator.language?.toLowerCase().startsWith('ta') ? 'ta' : 'en';
}
export function rememberLang(l: Lang) { try { localStorage.setItem('gh.lang', l); } catch { /* ignore */ } }
/** Navigation strings only have English and Tamil; Tanglish uses English there. */
export function dataLang(l: Lang): "en" | "ta" { return l === "ta" ? "ta" : "en"; }
export const navLangOf = dataLang;
