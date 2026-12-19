// Floating black pill navigation (spec section 3). The active item sits on a white capsule about 1.6x the item width.
// The capsule moves with transform only. Hook for the animation agent: the element has class "gh-nav__capsule".
import { createContext, useLayoutEffect, useRef, useState } from 'react';
import { useT } from '../i18n';
import { IconHome, IconPin, IconProfile, IconReport } from './Icons';

export type Tab = 'home' | 'map' | 'report' | 'profile';
const ITEMS: { id: Tab; labelKey: string; testId: string; icon: (p: { size?: number }) => JSX.Element }[] = [
  { id: 'home', labelKey: 'nav.home', testId: 'nav-home', icon: IconHome },
  { id: 'map', labelKey: 'nav.map', testId: 'nav-map', icon: IconPin },
  { id: 'report', labelKey: 'nav.report', testId: 'nav-report', icon: IconReport },
  { id: 'profile', labelKey: 'nav.profile', testId: 'nav-profile', icon: IconProfile },
];
export const CAPSULE_SCALE = 1.6;
/** Width of the icon box the capsule is sized from (spec section 3: about 1.6x the other items). */
export const ICON_BOX_PX = 40;
/** True while the floating nav is on screen. Shell reads it to leave room above the nav. */
export const NavVisibleContext = createContext(false);

export function BottomNav({ active, onSelect }: { active: Tab; onSelect: (t: Tab) => void }) {
  const t = useT();
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  const capsule = useRef<HTMLSpanElement | null>(null);
  const [, bump] = useState(0);
  const index = ITEMS.findIndex((i) => i.id === active);

  // Place the capsule over the active item. Measured, so it follows real widths (Tamil labels, text zoom).
  useLayoutEffect(() => {
    const place = () => {
      const el = refs.current[index];
      const cap = capsule.current;
      if (!el || !cap) return;
      // The capsule is 1.6x the icon box (about 40 px), centred on the item. Sized from the icon box, not the slot,
      // so it stays inside the pill and does not cover the neighbouring icons.
      const w = Math.min(el.offsetWidth, ICON_BOX_PX) * CAPSULE_SCALE;
      const x = el.offsetLeft + el.offsetWidth / 2 - w / 2;
      cap.style.width = `${w}px`;
      cap.style.transform = `translateX(${x}px)`;
      // Reduced motion: no slide. The capsule fades in at the new item instead (MOTION.md section 3).
      if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) {
        cap.classList.remove('gh-nav__capsule--fade');
        void cap.offsetWidth;
        cap.classList.add('gh-nav__capsule--fade');
      }
    };
    place();
    const onResize = () => { place(); bump((n) => n + 1); };
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, [index]);

  return (
    <nav className="gh-nav" aria-label={t('nav.label')} data-testid="bottom-nav">
      <div className="gh-nav__list" role="list">
        <span ref={capsule} className="gh-nav__capsule" aria-hidden="true" data-testid="nav-capsule" />
        {ITEMS.map((item, i) => {
          const Icon = item.icon;
          const isActive = item.id === active;
          const label = t(item.labelKey);
          return (
            <div role="listitem" key={item.id} style={{ height: '100%' }}>
              <button
                ref={(el) => { refs.current[i] = el; }}
                type="button"
                className="gh-nav__item"
                style={{ width: '100%' }}
                aria-current={isActive ? 'page' : undefined}
                aria-label={label}
                title={label}
                data-testid={item.testId}
                onClick={() => onSelect(item.id)}
              >
                <Icon size={24} />
              </button>
            </div>
          );
        })}
      </div>
    </nav>
  );
}
