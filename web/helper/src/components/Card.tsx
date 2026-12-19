// Grouped surface card: soft shadow, no hard border (spec section 1).
import type { ReactNode } from 'react';

export function Card({ title, children, testId, ariaLabel, white }: { title?: ReactNode; children: ReactNode; testId?: string; ariaLabel?: string; white?: boolean }) {
  return (
    <section className={white ? 'gh-card gh-card--white' : 'gh-card'} data-testid={testId} aria-label={ariaLabel ?? (typeof title === 'string' ? title : undefined)}>
      {title && <h2 className="gh-card__title">{title}</h2>}
      {children}
    </section>
  );
}
