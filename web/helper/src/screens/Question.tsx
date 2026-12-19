// Voice assistant (spec screen 3) wrapped around the existing question flow. Voice is not connected in this build:
// the mic is disabled, the transcript is labelled MOCK VOICE, and the answer buttons are the voice-free input.
// The animation agent wires the waveform and halos later (they are static here, as the spec requires when the mic is off).
import { useState } from 'react';
import type { Answers } from 'engine';
import { PillButton } from '../components/PillButton';
import { Shell } from '../components/Shell';
import { TileGrid } from '../components/TileGrid';
import { Chip } from '../components/Chip';
import { IconBack, IconCamera, IconMic, IconNote, IconShare } from '../components/Icons';
import { useT } from '../i18n';

type Q = 'Q1' | 'Q2' | 'Q3' | 'Q4' | 'Q5';
interface Opt { value: string; label: string }

const WAVE = [6, 10, 16, 10, 6];

export function QuestionScreen({ q, n, onAnswer, onBack, locationProblem, onKm, locationText }: {
  q: Q; n: number; locationProblem?: 'DENIED' | 'INACCURATE'; onKm?: () => void; locationText?: string;
  onAnswer: (key: keyof Answers, value: Answers[keyof Answers], q: Q) => void; onBack: () => void;
}) {
  const t = useT();
  const [signs, setSigns] = useState<string[]>([]);
  const [showLocation, setShowLocation] = useState(false);
  const yn: Opt[] = [{ value: 'yes', label: t('common.yes') }, { value: 'no', label: t('common.no') }, { value: 'unsure', label: t('common.not_sure') }];
  const Q1: Opt[] = [{ value: 'one', label: t('q1.one') }, { value: 'two', label: t('q1.two') }, { value: 'three_plus', label: t('q1.three_plus') }, { value: 'unsure', label: t('common.not_sure') }];
  const key: Record<Exclude<Q, 'Q4'>, keyof Answers> = { Q1: 'casualties', Q2: 'awake', Q3: 'breathing', Q5: 'canWalk' };
  const stop = <button type="button" className="gh-stop" disabled aria-label={t('voice.stop')} data-testid="voice-stop"><span style={{ width: 20, height: 20, borderRadius: 4, background: '#FFFFFF' }} /></button>;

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
    <div className="gh-mic-stage" aria-hidden="false">
      <span className="gh-halo gh-halo--2" aria-hidden="true" />
      <span className="gh-halo gh-halo--1" aria-hidden="true" />
      <div className="gh-wave" style={{ position: 'absolute', left: 0, top: '50%', transform: 'translateY(-50%)' }} aria-hidden="true">
        {WAVE.map((h, i) => <span key={`l${i}`} style={{ height: h }} />)}
      </div>
      <button type="button" className="gh-mic" disabled aria-label={t('voice.mic')} data-testid="voice-mic"><IconMic size={36} /></button>
      <div className="gh-wave" style={{ position: 'absolute', right: 0, top: '50%', transform: 'translateY(-50%)' }} aria-hidden="true">
        {[...WAVE].reverse().map((h, i) => <span key={`r${i}`} style={{ height: h }} />)}
      </div>
    </div>
  );

  const caption = <p className="gh-muted" style={{ textAlign: 'center', fontSize: 15 }} data-testid="voice-caption">{t('voice.caption')}</p>;

  const transcript = (
    <section className="gh-card" aria-label={t('voice.transcript')} data-testid="transcript">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
        <span className="gh-card__title">{t('voice.transcript')}</span>
        <Chip tone="neutral" testId="voice-mock-pill">{t('voice.mockPill')}</Chip>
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
        {header}{mic}{caption}{transcript}{quick}
        <h1 data-testid="question-title" id="answers" style={{ fontSize: 22 }}>{t(`${q.toLowerCase()}.title`)}</h1>
        <TileGrid selected={signs} onToggle={toggle} />
        <div style={{ display: 'flex', justifyContent: 'center' }}>{stop}</div>
      </Shell>
    );
  }
  const opts = q === 'Q1' ? Q1 : yn;
  return (
    <Shell screen="ASKING" footer={<PillButton variant="secondary" data-testid="back-bottom" onClick={onBack}>{t('voice.back')}</PillButton>}>
      {header}{mic}{caption}{transcript}{quick}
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
