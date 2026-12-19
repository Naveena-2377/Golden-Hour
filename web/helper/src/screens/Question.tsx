// Voice assistant (spec screen 3) wrapped around the existing question flow. No voice provider is connected in this
// build (voice/provider.ts), so the transcript reads MOCK VOICE. The mic shows the real microphone level only while
// the user has turned it on; the stream is released when this screen unmounts (question change or leaving).
// The answer buttons remain the always-available input (workflow step 7).
import { useState } from 'react';
import type { Answers } from 'engine';
import { PillButton } from '../components/PillButton';
import { Shell } from '../components/Shell';
import { TileGrid } from '../components/TileGrid';
import { Chip } from '../components/Chip';
import { IconBack, IconCamera, IconNote, IconShare } from '../components/Icons';
import { useT } from '../i18n';
import { useMicLevel } from '../voice/useMicLevel';
import { VoiceMicStage } from '../voice/Waveform';
import { transcriptPillKey } from '../voice/provider';

type Q = 'Q1' | 'Q2' | 'Q3' | 'Q4' | 'Q5';
interface Opt { value: string; label: string }

// Answers that can be corrected here. Sign tiles (Q4) are not correctable in this build: go back to change them.
const CORRECTABLE: { key: keyof Answers; q: Exclude<Q, 'Q4'> }[] = [
  { key: 'casualties', q: 'Q1' }, { key: 'awake', q: 'Q2' }, { key: 'breathing', q: 'Q3' }, { key: 'canWalk', q: 'Q5' },
];

export function QuestionScreen({ q, n, onAnswer, onBack, locationProblem, onKm, locationText, answers = {}, revisions = {} }: {
  q: Q; n: number; locationProblem?: 'DENIED' | 'INACCURATE'; onKm?: () => void; locationText?: string;
  answers?: Answers; revisions?: Record<string, number>;
  onAnswer: (key: keyof Answers, value: Answers[keyof Answers], q: Q, baseRevision?: number) => void; onBack: () => void;
}) {
  const t = useT();
  const [signs, setSigns] = useState<string[]>([]);
  const [showLocation, setShowLocation] = useState(false);
  const [micOn, setMicOn] = useState(false);
  const [editing, setEditing] = useState<keyof Answers | null>(null);
  const meter = useMicLevel(micOn);
  const yn: Opt[] = [{ value: 'yes', label: t('common.yes') }, { value: 'no', label: t('common.no') }, { value: 'unsure', label: t('common.not_sure') }];
  const Q1: Opt[] = [{ value: 'one', label: t('q1.one') }, { value: 'two', label: t('q1.two') }, { value: 'three_plus', label: t('q1.three_plus') }, { value: 'unsure', label: t('common.not_sure') }];
  const key: Record<Exclude<Q, 'Q4'>, keyof Answers> = { Q1: 'casualties', Q2: 'awake', Q3: 'breathing', Q5: 'canWalk' };
  const optionsFor = (k: keyof Answers): Opt[] => (k === 'casualties' ? Q1 : yn);
  const valueLabel = (k: keyof Answers, v: unknown): string => optionsFor(k).find((o) => o.value === v)?.label ?? String(v);

  // Each recorded answer shows its revision. A correction is a new revision; the view names the revision it saw,
  // so a stale change is rejected in App.tsx (workflow step 8).
  const recorded = CORRECTABLE.some((c) => answers[c.key] !== undefined) ? (
    <section className="gh-card" aria-label={t('obs.recorded')} data-testid="recorded-obs">
      <h2 className="gh-card__title">{t('obs.recorded')}</h2>
      <p className="gh-small">{t('obs.revisionHint')}</p>
      {CORRECTABLE.filter((c) => answers[c.key] !== undefined).map((c) => {
        const rev = revisions[c.key] ?? 0;
        return (
          <div key={c.key} className="gh-stack" data-testid={`obs-${c.key}`}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <span style={{ fontWeight: 600 }}>{valueLabel(c.key, answers[c.key])}</span>
              <Chip tone="neutral" testId={`rev-${c.key}`}>{t('obs.revision', { n: rev })}</Chip>
            </div>
            {editing === c.key ? (
              <div className="gh-stack" data-testid={`correct-options-${c.key}`}>
                {optionsFor(c.key).map((o) => (
                  <PillButton key={o.value} variant="secondary" small data-testid={`correct-${c.key}-${o.value}`}
                    onClick={() => { onAnswer(c.key, o.value as never, c.q, rev); setEditing(null); }}>{o.label}</PillButton>
                ))}
                <button type="button" className="gh-link-button" style={{ alignSelf: 'flex-start', padding: 0 }} data-testid={`correct-cancel-${c.key}`} onClick={() => setEditing(null)}>{t('obs.cancel')}</button>
              </div>
            ) : (
              <button type="button" className="gh-link-button" style={{ alignSelf: 'flex-start', padding: 0 }} data-testid={`correct-${c.key}`} onClick={() => setEditing(c.key)}>{t('obs.correct')}</button>
            )}
          </div>
        );
      })}
    </section>
  ) : null;
  const stop = (
    <button type="button" className="gh-stop" disabled={!micOn} onClick={() => setMicOn(false)} aria-label={t('voice.stop')} data-testid="voice-stop">
      <span style={{ width: 20, height: 20, borderRadius: 4, background: '#FFFFFF' }} />
    </button>
  );

  const header = (
    <>
      <div style={{ display: 'grid', gridTemplateColumns: '44px 1fr 44px', alignItems: 'center' }}>
        <button type="button" className="gh-icon-button" aria-label={t('voice.back')} data-testid="back" onClick={onBack}><IconBack /></button>
        <h1 style={{ textAlign: 'center', fontSize: 20 }}>{t('voice.title')}</h1>
        <span />
      </div>
      <div className="gh-progress" data-testid="progress" style={{ fontSize: 14, color: 'var(--gh-grey-600)', fontWeight: 600 }}>{t('q.progress', { n })}</div>
    </>
  );

  const mic = (
    <VoiceMicStage on={micOn} status={meter.status} level={meter.level} onToggle={() => setMicOn((v) => !v)} />
  );

  const caption = <p className="gh-muted" style={{ textAlign: 'center', fontSize: 15 }} data-testid="voice-note">{t('voice.caption')}</p>;

  const transcript = (
    <section className="gh-card" aria-label={t('voice.transcript')} data-testid="transcript">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
        <span className="gh-card__title">{t('voice.transcript')}</span>
        <Chip tone="neutral" testId="voice-mock-pill">{t(transcriptPillKey())}</Chip>
      </div>
      <p data-testid="voice-quote" style={{ fontSize: 16 }}>“{t(`${q.toLowerCase()}.title`)}”</p>
      <p className="gh-small">{t('voice.waiting')}</p>
    </section>
  );

  const quick = (
    <section aria-label={t('voice.quick')} className="gh-stack">
      <span className="gh-small" style={{ fontWeight: 600 }}>{t('voice.quick')}</span>
      <div className="gh-quick">
        <button type="button" data-testid="quick-share" aria-pressed={showLocation} onClick={() => setShowLocation((v) => !v)}><IconShare size={22} />{t('voice.share')}</button>
        <button type="button" disabled data-testid="quick-photo"><IconCamera size={22} />{t('voice.photo')}<span className="gh-small" style={{ fontSize: 11 }}>{t('voice.photoNa')}</span></button>
        <button type="button" data-testid="quick-details" onClick={() => document.getElementById('answers')?.scrollIntoView({ block: 'start' })}><IconNote size={22} />{t('voice.details')}<span className="gh-small" style={{ fontSize: 11 }}>{t('voice.detailsHint')}</span></button>
      </div>
      {showLocation && locationText && <p className="gh-notice" data-testid="location-line-voice">{t('voice.locationLine', { where: locationText })}</p>}
      {locationProblem && onKm && (
        <div className="gh-notice gh-stack" data-testid="loc-problem">
          <span>{t(locationProblem === 'DENIED' ? 'gps.denied' : 'gps.inaccurate')}</span>
          <button type="button" className="gh-link-button" style={{ alignSelf: 'flex-start', padding: 0 }} data-testid="enter-km-inline" onClick={onKm}>{t('result.enter_km')}</button>
        </div>
      )}
    </section>
  );

  if (q === 'Q4') {
    const toggle = (id: string) => setSigns((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));
    return (
      <Shell screen="ASKING" footer={<>
        <PillButton data-testid="q4-continue" disabled={signs.length === 0} onClick={() => onAnswer('signs', signs, q)}>{t('common.continue')}</PillButton>
        <PillButton variant="secondary" data-testid="q4-none" onClick={() => onAnswer('signs', [], q)}>{t('q4.none')}</PillButton>
      </>}>
        {header}{mic}{caption}{transcript}{recorded}{quick}
        <h1 data-testid="question-title" id="answers" style={{ fontSize: 22 }}>{t(`${q.toLowerCase()}.title`)}</h1>
        <TileGrid selected={signs} onToggle={toggle} />
        <div style={{ display: 'flex', justifyContent: 'center' }}>{stop}</div>
      </Shell>
    );
  }
  const opts = q === 'Q1' ? Q1 : yn;
  return (
    <Shell screen="ASKING" footer={<PillButton variant="secondary" data-testid="back-bottom" onClick={onBack}>{t('voice.back')}</PillButton>}>
      {header}{mic}{caption}{transcript}{recorded}{quick}
      <section id="answers" className="gh-stack" aria-label={t('voice.answer')}>
        <h1 data-testid="question-title" style={{ fontSize: 22 }}>{t(`${q.toLowerCase()}.title`)}</h1>
        {opts.map((o) => (
          <PillButton key={o.value} variant="secondary" data-testid={`answer-${o.value}`} onClick={() => onAnswer(key[q], o.value as never, q)}>{o.label}</PillButton>
        ))}
      </section>
      <div style={{ display: 'flex', justifyContent: 'center' }}>{stop}</div>
    </Shell>
  );
}
