// Language dropdown (English, Tamil, Tanglish). Labels are language names, not translated.
import { createContext, useContext } from 'react';
import { useT, useLang, type Lang } from '../i18n';

/** Provided by App. Null outside the app (tests that render a screen alone get a no-op). */
export const LangSetContext = createContext<((l: Lang) => void) | null>(null);

export function LangSelect({ onChange, testId = 'lang-select' }: { onChange?: (l: Lang) => void; testId?: string }) {
  const t = useT(); const lang = useLang(); const setter = useContext(LangSetContext);
  const set = onChange ?? setter ?? (() => {});
  return (
    <label style={{ display: 'inline-flex' }}>
      <span className="gh-sr-only">{t('lang.label')}</span>
      <select className="gh-select" data-testid={testId} value={lang} onChange={(e) => set(e.target.value as Lang)} style={{ fontSize: 14, minHeight: 36, padding: '6px 30px 6px 12px' }}>
        <option value="en">{t('lang.en')}</option>
        <option value="ta" lang="ta">{t('lang.ta')}</option>
        <option value="tg">{t('lang.tg')}</option>
      </select>
    </label>
  );
}
