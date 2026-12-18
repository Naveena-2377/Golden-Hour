// OWNER: M4. Every screen renders inside Shell so 108/112 + DEMO banner can never be forgotten.
import { createContext, useContext, type ReactNode } from 'react';
import { EmergencyBar } from './EmergencyBar';
import { DemoBanner } from './Banner';
import { useLang, useT, type Lang } from '../i18n';

export interface ShellCtxValue { onLang: (l: Lang) => void; onCallTap?: (n: '108' | '112', s: string) => void }
export const ShellCtx = createContext<ShellCtxValue>({ onLang: () => {} });

export function Shell({ screen, children, footer }: { screen: string; children: ReactNode; footer?: ReactNode }) {
  const t = useT(); const lang = useLang(); const { onLang, onCallTap } = useContext(ShellCtx);
  return (
    <div className="app" data-screen={screen}>
      <EmergencyBar screen={screen} onTap={onCallTap} />
      <DemoBanner />
      <main className="main">
        <div className="topline">
          <span className="small">{t('app.supports_108')}</span>
          <button type="button" className="btn-link" data-testid="lang-switch" lang={lang === 'en' ? 'ta' : 'en'} onClick={() => onLang(lang === 'en' ? 'ta' : 'en')}>{t('lang.switch')}</button>
        </div>
        {children}
      </main>
      {footer && <div className="footer-actions"><div className="inner">{footer}</div></div>}
    </div>
  );
}
