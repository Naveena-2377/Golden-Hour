// OWNER: M4. Every screen renders inside Shell so 108/112 + DEMO banner can never be forgotten.
import type { ReactNode } from 'react';
import { EmergencyBar } from './EmergencyBar';
import { DemoBanner } from './Banner';
import { useLang, useT, type Lang } from '../i18n';

export function Shell({ screen, children, footer, onLang, onCallTap }: {
  screen: string; children: ReactNode; footer?: ReactNode; onLang: (l: Lang) => void; onCallTap?: (n: '108' | '112', s: string) => void;
}) {
  const t = useT(); const lang = useLang();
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
