// Compatibility wrapper used by v1 screens until they are rebuilt. Maps v1 variants to v2 pills.
// There is no link variant: emergency numbers never become phone links (see CallSimulation).
import type { ButtonHTMLAttributes, ReactNode } from 'react';
import { PillButton, type PillVariant } from './PillButton';

type Variant = 'primary' | 'secondary' | 'danger';
const map: Record<Variant, PillVariant> = { primary: 'ink', secondary: 'secondary', danger: 'red' };

export function BigButton({ variant = 'primary', children, ...rest }: { variant?: Variant; big?: boolean; children: ReactNode } & ButtonHTMLAttributes<HTMLButtonElement>) {
  const { big: _big, ...props } = rest as ButtonHTMLAttributes<HTMLButtonElement> & { big?: boolean };
  return <PillButton variant={map[variant]} {...props}>{children}</PillButton>;
}
