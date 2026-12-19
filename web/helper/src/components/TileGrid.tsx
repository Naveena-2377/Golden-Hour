// OWNER: M4. Q4 tile grid. Icons support the label, never replace it (emoji = zero bundle cost; swap for SVG if device coverage is poor).
import { useT } from '../i18n';

export const TILES: { id: string; icon: string }[] = [
  { id: 'T01', icon: '🩸' }, { id: 'T02', icon: '😰' }, { id: 'T03', icon: '💨' }, { id: 'T04', icon: '🤕' },
  { id: 'T05', icon: '🎯' }, { id: 'T06', icon: '🧣' }, { id: 'T07', icon: '🦵' }, { id: 'T08', icon: '🦴' },
  { id: 'T09', icon: '✂️' }, { id: 'T10', icon: '🧊' }, { id: 'T11', icon: '🚗' },
];

export function TileGrid({ selected, onToggle }: { selected: string[]; onToggle: (id: string) => void }) {
  const t = useT();
  return (
    <div className="tiles" role="group" aria-label={t('q4.title')}>
      {TILES.map(({ id, icon }) => {
        const on = selected.includes(id);
        return (
          <button key={id} type="button" className="tile" aria-pressed={on} data-testid={`tile-${id}`} onClick={() => onToggle(id)}>
            <span className="tile__icon" aria-hidden="true">{icon}</span>
            <span className="tile__label">{t(`tile.${id}`)}</span>
            {on && <span className="tile__tick" aria-hidden="true">✓</span>}
          </button>
        );
      })}
    </div>
  );
}
