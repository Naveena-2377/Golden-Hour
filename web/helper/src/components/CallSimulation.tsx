// Emergency call simulation. Every call action in the app (108, 112, hospital) comes here. Nothing dials.
// The only emergency-call behaviour in this build (DESIGN_SPEC section 6). Do not add a real call fallback.
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { useT } from '../i18n';

export type CallTarget = { kind: '108' } | { kind: '112' } | { kind: 'hospital'; name: string };
type Opener = (target: CallTarget) => void;

const CallContext = createContext<Opener>(() => {});
export function useCallSimulation(): Opener { return useContext(CallContext); }

export function CallSimulationProvider({ children, onCall }: { children: ReactNode; onCall?: (t: CallTarget) => void }) {
  const [target, setTarget] = useState<CallTarget | null>(null);
  const open = useCallback<Opener>((t) => { onCall?.(t); setTarget(t); }, [onCall]);
  return (
    <CallContext.Provider value={open}>
      {children}
      {target && <CallDialog target={target} onClose={() => setTarget(null)} />}
    </CallContext.Provider>
  );
}

function CallDialog({ target, onClose }: { target: CallTarget; onClose: () => void }) {
  const t = useT();
  const btn = useRef<HTMLButtonElement | null>(null);
  useEffect(() => {
    btn.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  const body = target.kind === 'hospital' ? t('sim.bodyHospital', { name: target.name }) : t(target.kind === '108' ? 'sim.body108' : 'sim.body112');
  return (
    <div className="gh-scrim" data-testid="sim-scrim" onClick={onClose}>
      <div className="gh-dialog" role="dialog" aria-modal="true" aria-label={t('sim.label')} data-testid="sim-dialog" onClick={(e) => e.stopPropagation()}>
        <p data-testid="sim-text">{body}</p>
        <button ref={btn} type="button" className="gh-pill gh-pill--ink gh-pill--block" data-testid="sim-close" onClick={onClose}>{t('sim.understood')}</button>
      </div>
    </div>
  );
}
