// Voice provider status for this build. No voice provider (transcript and observation service) is connected, so the
// transcript pill reads MOCK VOICE (DESIGN_SPEC section 8; workflow step 7). Change only when a provider is connected.
export const voiceProviderConnected = false;

/** The i18n key for the transcript pill. MOCK VOICE until a provider is connected. */
export function transcriptPillKey(connected: boolean = voiceProviderConnected): 'voice.live' | 'voice.mockPill' {
  return connected ? 'voice.live' : 'voice.mockPill';
}
