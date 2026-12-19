// Pill buttons. red = emergency actions only (Start, Call 108). ink = default action. secondary = neutral.
import type { ButtonHTMLAttributes, ReactNode } from 'react';

export type PillVariant = 'red' | 'ink' | 'secondary';

export function PillButton({ variant = 'ink', block = true, small, children, className, ...rest }: {
  variant?: PillVariant; block?: boolean; small?: boolean; children: ReactNode;
} & ButtonHTMLAttributes<HTMLButtonElement>) {
  const cls = ['gh-pill', `gh-pill--${variant}`, block ? 'gh-pill--block' : '', small ? 'gh-pill--small' : '', className ?? ''].filter(Boolean).join(' ');
  return <button type="button" className={cls} {...rest}>{children}</button>;
}
