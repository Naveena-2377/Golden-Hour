// OWNER: M4. Strings come from config/i18n (M1 owns the files). Falls back to English, then to the key.
import { createContext, useContext } from 'react';
import en from '../../../../config/i18n/en.json';
import ta from '../../../../config/i18n/ta.json';

export type Lang = 'en' | 'ta';
const dict: Record<Lang, Record<string, string>> = { en, ta };

export function translate(lang: Lang, key: string, vars?: Record<string, string | number>): string {
  let s = dict[lang][key] || dict.en[key] || key;
  if (vars) for (const [k, v] of Object.entries(vars)) s = s.split(`{${k}}`).join(String(v));
  return s;
}
export const LangContext = createContext<Lang>('en');
export function useT() {
  const lang = useContext(LangContext);
  return (key: string, vars?: Record<string, string | number>) => translate(lang, key, vars);
}
export function useLang(): Lang { return useContext(LangContext); }
export function initialLang(): Lang {
  try { const s = localStorage.getItem('gh.lang'); if (s === 'en' || s === 'ta') return s; } catch { /* storage may be blocked */ }
  return typeof navigator !== 'undefined' && navigator.language?.toLowerCase().startsWith('ta') ? 'ta' : 'en';
}
export function rememberLang(l: Lang) { try { localStorage.setItem('gh.lang', l); } catch { /* ignore */ } }
