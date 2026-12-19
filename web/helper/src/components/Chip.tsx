// Small label chip. Tones carry meaning only in combination with text (never colour alone).
import type { ReactNode } from 'react';

export type ChipTone = 'neutral' | 'demo' | 'red' | 'evidence' | 'grey' | 'ok';

export function Chip({ tone = 'neutral', children, testId }: { tone?: ChipTone; children: ReactNode; testId?: string }) {
  const map: Record<ChipTone, string> = { neutral: '', demo: 'gh-chip--demo', red: 'gh-chip--red', evidence: 'gh-chip--evidence', grey: 'gh-chip--grey', ok: 'gh-chip--ok' };
  return <span className={`gh-chip ${map[tone]}`.trim()} data-testid={testId}>{children}</span>;
}
