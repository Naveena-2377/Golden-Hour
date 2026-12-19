// OWNER: M4. FR-07: one question per screen, full-width answers at the bottom, back button. FR-08: "Not sure" is a first-class answer.
import { useState } from 'react';
import type { Answers } from 'engine';
import { BigButton } from '../components/BigButton';
import { Shell } from '../components/Shell';
import { TileGrid } from '../components/TileGrid';
import { useT } from '../i18n';

type Q = 'Q1' | 'Q2' | 'Q3' | 'Q4' | 'Q5';
interface Opt { value: string; label: string }

export function QuestionScreen({ q, n, onAnswer, onBack, locationProblem, onKm }: {
  q: Q; n: number; locationProblem?: 'DENIED' | 'INACCURATE'; onKm?: () => void; onAnswer: (key: keyof Answers, value: Answers[keyof Answers], q: Q) => void; onBack: () => void;
}) {
  const t = useT();
  const [signs, setSigns] = useState<string[]>([]);
  const yn: Opt[] = [{ value: 'yes', label: t('common.yes') }, { value: 'no', label: t('common.no') }, { value: 'unsure', label: t('common.not_sure') }];
  const Q1: Opt[] = [{ value: 'one', label: t('q1.one') }, { value: 'two', label: t('q1.two') }, { value: 'three_plus', label: t('q1.three_plus') }, { value: 'unsure', label: t('common.not_sure') }];
  const key: Record<Exclude<Q, 'Q4'>, keyof Answers> = { Q1: 'casualties', Q2: 'awake', Q3: 'breathing', Q5: 'canWalk' };
  const back = <BigButton variant="secondary" data-testid="back" onClick={onBack}>{t('common.back')}</BigButton>;

  const title = (
    <>
      <div className="progress" data-testid="progress">{t('q.progress', { n })}</div>
      <h1 data-testid="question-title">{t(`${q.toLowerCase()}.title`)}</h1>
      {locationProblem && onKm && (
        <div className="notice stack" data-testid="loc-problem">
          <span>{t(locationProblem === 'DENIED' ? 'gps.denied' : 'gps.inaccurate')}</span>
          <button type="button" className="btn-link" data-testid="enter-km-inline" onClick={onKm}>{t('result.enter_km')}</button>
        </div>
      )}
    </>
  );

  if (q === 'Q4') {
    const toggle = (id: string) => setSigns((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));
    return (
      <Shell screen="ASKING" footer={<>
        <BigButton data-testid="q4-continue" disabled={signs.length === 0} onClick={() => onAnswer('signs', signs, q)}>{t('common.continue')}</BigButton>
        <BigButton variant="secondary" data-testid="q4-none" onClick={() => onAnswer('signs', [], q)}>{t('q4.none')}</BigButton>
        {back}
      </>}>
        {title}
        <TileGrid selected={signs} onToggle={toggle} />
      </Shell>
    );
  }
  const opts = q === 'Q1' ? Q1 : yn;
  return (
    <Shell screen="ASKING" footer={<>
      {opts.map((o) => (
        <BigButton key={o.value} big data-testid={`answer-${o.value}`} onClick={() => onAnswer(key[q], o.value as never, q)}>{o.label}</BigButton>
      ))}
      {back}
    </>}>
      {title}
    </Shell>
  );
}
