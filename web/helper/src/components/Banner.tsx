// Plain notice box (not emergency red). The DEMO state lives in the emergency bar.
import type { ReactNode } from 'react';

export function Notice({ children, testId }: { children: ReactNode; testId?: string }) {
  return <div className="gh-notice" role="status" data-testid={testId}>{children}</div>;
}
