// Every screen renders inside Shell: emergency bar (Call 108 + DEMO chip) is always present.
import type { ReactNode } from 'react';
import { EmergencyBar } from './EmergencyBar';
import { LangSelect, LangSetContext } from './LangSelect';
import { useContext } from 'react';
import { NavVisibleContext } from './BottomNav';

export function Shell({ screen, children, footer, nav, fullBleed, hideLang }: { screen: string; children?: ReactNode; footer?: ReactNode; nav?: ReactNode; fullBleed?: boolean; hideLang?: boolean }) {
  const hasLang = !hideLang && useContext(LangSetContext) !== null;
  const navVisible = useContext(NavVisibleContext);
  return (
    <div className={fullBleed ? 'gh-app gh-app--nav' : 'gh-app'} data-screen={screen}>
      <EmergencyBar />
      {fullBleed ? children : (
        <main className={`${navVisible || nav ? 'gh-main gh-main--tabbed' : 'gh-main'} gh-screen-enter`}>
          {hasLang && <div style={{ display: 'flex', justifyContent: 'flex-end' }}><LangSelect /></div>}
          {children}
        </main>
      )}
      {footer && <div className="gh-footer"><div className="gh-stack">{footer}</div></div>}
      {nav}
    </div>
  );
}
