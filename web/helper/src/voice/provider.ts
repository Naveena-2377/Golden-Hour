// Transcript status for the voice screen (DESIGN_SPEC section 8). Derived from the live speech hook (voice/speech.ts),
// never hard-coded: listening while recognition runs, unavailable when the browser has no speech recognition or the
// permission was refused, off otherwise. Speech is shown as text only; answers still come from the buttons.

export type VoiceStatus = 'listening' | 'unavailable' | 'off';

export interface VoiceStatusInput { supported: boolean; listening: boolean; denied: boolean }

export function voiceStatusOf(s: VoiceStatusInput): VoiceStatus {
  if (!s.supported || s.denied) return 'unavailable';
  return s.listening ? 'listening' : 'off';
}

/** The i18n key for the transcript status pill. */
export function transcriptPillKey(status: VoiceStatus = 'off'): 'voice.live' | 'voice.unavailable' | 'voice.off' {
  if (status === 'listening') return 'voice.live';
  if (status === 'unavailable') return 'voice.unavailable';
  return 'voice.off';
}
