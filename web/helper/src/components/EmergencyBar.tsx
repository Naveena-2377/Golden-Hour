// Fixed top bar on every screen: DEMO chip and Call 108 (and 112). Calls open the simulation popup, never the dialler.
import { useT } from '../i18n';
import { useCallSimulation } from './CallSimulation';
import { Chip } from './Chip';
import { IconPhone } from './Icons';

export function EmergencyBar() {
  const t = useT();
  const call = useCallSimulation();
  return (
    <header className="gh-bar" data-testid="emergency-bar">
      <span data-testid="demo-banner" style={{ display: 'inline-flex' }}><Chip tone="demo">{t('bar.demo')}</Chip></span>
      <span className="gh-bar__spacer" />
      <button type="button" className="gh-link-button" style={{ minHeight: 36, padding: '0 6px', textDecoration: 'none', fontSize: 14 }} data-testid="call-112" onClick={() => call({ kind: '112' })}>{t('bar.call112')}</button>
      <button type="button" className="gh-pill gh-pill--red gh-pill--small" data-testid="call-108" onClick={() => call({ kind: '108' })} aria-label={t('bar.call108')}>
        <IconPhone size={16} />{t('bar.call108')}
      </button>
    </header>
  );
}
