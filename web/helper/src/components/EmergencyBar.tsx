// OWNER: M4. FR-02: fixed tel:108 / tel:112 on every screen. Never hidden by banners or keyboards.
import { useT } from '../i18n';

export function EmergencyBar({ screen, onTap }: { screen: string; onTap?: (n: '108' | '112', screen: string) => void }) {
  const t = useT();
  return (
    <nav className="eb" aria-label="Emergency calls">
      <a href="tel:108" data-testid="call-108" onClick={() => onTap?.('108', screen)}>{t('common.call_108')}</a>
      <a href="tel:112" data-testid="call-112" onClick={() => onTap?.('112', screen)}>{t('common.call_112')}</a>
    </nav>
  );
}
