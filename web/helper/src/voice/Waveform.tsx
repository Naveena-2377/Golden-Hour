// Voice assistant stage (spec screen 3): red mic in a circle, halos, and waveform bars on each side driven by the
// smoothed microphone level. Presentational. The caller owns the mic state (see screens/Question.tsx), so the
// stream is released when the caller unmounts. Bars scale with transform only (MOTION.md section 4).
import type { CSSProperties } from 'react';
import { useT } from '../i18n';
import { IconMic } from '../components/Icons';
import type { MicStatus } from './useMicLevel';

/** Bar heights per position, from the centre outwards. */
export const BAR_WEIGHTS = [0.45, 0.7, 1, 0.7, 0.45];
export const FLAT_SCALE = 0.15;

/** Scale for one bar. Flat when the mic is off, denied, unsupported, or silent. */
export function barScale(level: number, weight: number, live: boolean): number {
  if (!live) return FLAT_SCALE;
  const l = Math.min(1, Math.max(0, level));
  return FLAT_SCALE + (1 - FLAT_SCALE) * l * weight;
}

export function Waveform({ side, level, live }: { side: 'left' | 'right'; level: number; live: boolean }) {
  const weights = side === 'left' ? BAR_WEIGHTS : [...BAR_WEIGHTS].reverse();
  const pos: CSSProperties = side === 'left'
    ? { position: 'absolute', left: 0, top: '50%', transform: 'translateY(-50%)' }
    : { position: 'absolute', right: 0, top: '50%', transform: 'translateY(-50%)' };
  return (
    <div className="gh-wave" style={pos} aria-hidden="true" data-testid={`wave-${side}`} data-live={live ? 'true' : 'false'}>
      {weights.map((w, i) => (
        <span key={i} style={{ transform: `scaleY(${barScale(level, w, live).toFixed(3)})` }} />
      ))}
    </div>
  );
}

/** Halo class. The pulse class is added only while the mic is live (MOTION.md section 4). */
export function haloClass(n: 1 | 2, live: boolean): string {
  return `gh-halo gh-halo--${n}${live ? ' gh-halo--pulse' : ''}`;
}

const CAPTION: Record<MicStatus, string> = {
  off: 'voice.capOff',
  requesting: 'voice.capRequesting',
  live: 'voice.capLive',
  denied: 'voice.capDenied',
  unsupported: 'voice.capUnsupported',
};

export function VoiceMicStage({ on, status, level, onToggle }: { on: boolean; status: MicStatus; level: number; onToggle: () => void }) {
  const t = useT();
  const live = status === 'live';
  return (
    <div className="gh-voice">
      <div className="gh-mic-stage" data-listening={live ? 'true' : 'false'}>
        <span className={haloClass(2, live)} aria-hidden="true" data-testid="halo-2" />
        <span className={haloClass(1, live)} aria-hidden="true" data-testid="halo-1" />
        <Waveform side="left" level={level} live={live} />
        <button
          type="button"
          className="gh-mic"
          aria-pressed={on}
          aria-label={on ? t('voice.micOn') : t('voice.micOff')}
          disabled={status === 'unsupported'}
          onClick={onToggle}
          data-testid="voice-mic"
        >
          <IconMic size={36} />
        </button>
        <Waveform side="right" level={level} live={live} />
      </div>
      <p className="gh-muted" style={{ textAlign: 'center', fontSize: 15 }} aria-live="polite" data-testid="voice-caption" data-status={status}>
        {t(CAPTION[status])}
      </p>
    </div>
  );
}
