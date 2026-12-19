// OWNER: M4. Urgency = colour + icon SHAPE + word (NFR-06). Red: octagon, Yellow: triangle, Green: circle with tick.
import type { Colour } from 'engine';
import { useT } from '../i18n';

function Icon({ colour }: { colour: Colour }) {
  const common = { 'aria-hidden': true, viewBox: '0 0 36 36', fill: 'none', stroke: 'currentColor', strokeWidth: 3, strokeLinejoin: 'round' as const, strokeLinecap: 'round' as const };
  if (colour === 'red') return <svg {...common}><path d="M11 3h14l8 8v14l-8 8H11L3 25V11z" /><path d="M18 10v10M18 25v1" /></svg>;
  if (colour === 'yellow') return <svg {...common}><path d="M18 4 34 31H2z" /><path d="M18 14v8M18 26v1" /></svg>;
  return <svg {...common}><circle cx="18" cy="18" r="15" /><path d="m10 19 6 6 11-12" /></svg>;
}
export function UrgencyBadge({ colour }: { colour: Colour }) {
  const t = useT();
  return <div className={`urgency urgency--${colour}`} data-testid="urgency" data-colour={colour} role="status"><Icon colour={colour} /><span>{t(`result.urgency.${colour}`)}</span></div>;
}
