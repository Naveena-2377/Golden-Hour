// OWNER: M4. DEMO banner is permanent (FR-22). Do not remove without all four members agreeing.
import type { ReactNode } from 'react';
import { useT } from '../i18n';

export function DemoBanner() {
  const t = useT();
  return <div className="banner banner--demo" role="note" data-testid="demo-banner">{t('app.demo_banner')}</div>;
}
export function Notice({ children, testId }: { children: ReactNode; testId?: string }) {
  return <div className="notice" role="status" data-testid={testId}>{children}</div>;
}
