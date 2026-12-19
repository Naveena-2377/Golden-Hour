// Radio row: whole row is the target (min 52 px). Selected row shows a red check (spec screen 2).
import type { ReactNode } from 'react';
import { IconCheck } from './Icons';

export function RadioRow({ label, sub, selected, onSelect, testId, disabled }: {
  label: ReactNode; sub?: ReactNode; selected: boolean; onSelect: () => void; testId?: string; disabled?: boolean;
}) {
  return (
    <button type="button" role="radio" aria-checked={selected} className="gh-radio" data-testid={testId} disabled={disabled} onClick={onSelect}>
      <span>
        <span style={{ fontWeight: 600 }}>{label}</span>
        {sub && <span className="gh-radio__sub">{sub}</span>}
      </span>
      <span className="gh-radio__mark" aria-hidden="true">{selected && <IconCheck size={16} />}</span>
    </button>
  );
}
