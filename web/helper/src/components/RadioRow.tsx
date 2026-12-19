// Radio row: whole row is the target (min 52 px). Selected row shows a red check (spec screen 2).
import type { ReactNode } from 'react';
import { IconCheck } from './Icons';

// tone "red" is for emergency choices only (contact status). Every other choice uses "ink" (DESIGN_SPEC section 2).
export function RadioRow({ label, sub, selected, onSelect, testId, disabled, tone = 'red' }: {
  label: ReactNode; sub?: ReactNode; selected: boolean; onSelect: () => void; testId?: string; disabled?: boolean; tone?: 'red' | 'ink';
}) {
  return (
    <button type="button" role="radio" aria-checked={selected} className={tone === 'ink' ? 'gh-radio gh-radio--ink' : 'gh-radio'} data-testid={testId} disabled={disabled} onClick={onSelect}>
      <span>
        <span style={{ fontWeight: 600 }}>{label}</span>
        {sub && <span className="gh-radio__sub">{sub}</span>}
      </span>
      <span className="gh-radio__mark" aria-hidden="true">{selected && <IconCheck size={16} />}</span>
    </button>
  );
}
