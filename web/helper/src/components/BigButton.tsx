// OWNER: M4. Full-width, >= 48 px target.
import type { ButtonHTMLAttributes, AnchorHTMLAttributes, ReactNode } from 'react';

type Variant = 'primary' | 'secondary' | 'danger';
const cls = (v: Variant, big?: boolean) => `btn${v === 'secondary' ? ' btn--secondary' : v === 'danger' ? ' btn--danger' : ''}${big ? ' btn--big' : ''}`;

export function BigButton({ variant = 'primary', big, children, ...rest }: { variant?: Variant; big?: boolean; children: ReactNode } & ButtonHTMLAttributes<HTMLButtonElement>) {
  return <button type="button" className={cls(variant, big)} {...rest}>{children}</button>;
}
export function BigLink({ variant = 'primary', big, children, ...rest }: { variant?: Variant; big?: boolean; children: ReactNode } & AnchorHTMLAttributes<HTMLAnchorElement>) {
  return <a className={cls(variant, big)} {...rest}>{children}</a>;
}
