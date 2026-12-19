// Q4 symptom tiles. Icons support the label, never replace it.
import { useT } from '../i18n';

export const TILES: { id: string; icon: string }[] = [
  { id: 'T01', icon: '🩸' }, { id: 'T02', icon: '😰' }, { id: 'T03', icon: '💨' }, { id: 'T04', icon: '🤕' },
  { id: 'T05', icon: '🎯' }, { id: 'T06', icon: '🧣' }, { id: 'T07', icon: '🦵' }, { id: 'T08', icon: '🦴' },
  { id: 'T09', icon: '✂️' }, { id: 'T10', icon: '🧊' }, { id: 'T11', icon: '🚗' },
];

export function TileGrid({ selected, onToggle }: { selected: string[]; onToggle: (id: string) => void }) {
  const t = useT();
  return (
    <div className="gh-tiles" role="group" aria-label={t('q4.title')}>
      {TILES.map(({ id, icon }) => {
        const on = selected.includes(id);
        return (
          <button key={id} type="button" className="gh-tile" aria-pressed={on} data-testid={`tile-${id}`} onClick={() => onToggle(id)}>
            <span aria-hidden="true" style={{ fontSize: 22, width: 28, textAlign: 'center' }}>{icon}</span>
            <span style={{ flex: 1, overflowWrap: 'anywhere' }}>{t(`tile.${id}`)}</span>
            {on && <span aria-hidden="true" style={{ fontWeight: 800 }}>✓</span>}
          </button>
        );
      })}
    </div>
  );
}
