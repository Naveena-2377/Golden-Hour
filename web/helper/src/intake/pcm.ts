// Microphone audio for the server's speech-to-text: 16 kHz mono signed 16-bit PCM. Audio stays in memory and is
// sent only to the Golden Hour server for transcription; nothing is stored on the device.
// Long speech is sent in segments while the bystander is still talking (Sarvam's REST limit is 30 s per request).

/** A segment is cut after this much audio, at the quietest point in the last SEARCH_SECONDS (so words stay whole). */
export const SEGMENT_SECONDS = 20;
const SEARCH_SECONDS = 3;

export function downsampleTo16k(input: Float32Array, inRate: number, outRate = 16000): Float32Array {
  if (inRate === outRate) return input;
  const ratio = inRate / outRate;
  const out = new Float32Array(Math.floor(input.length / ratio));
  for (let i = 0; i < out.length; i++) {
    const pos = i * ratio;
    const i0 = Math.floor(pos), i1 = Math.min(i0 + 1, input.length - 1);
    const frac = pos - i0;
    out[i] = input[i0] * (1 - frac) + input[i1] * frac;
  }
  return out;
}

export function floatToPcm16(input: Float32Array): Int16Array {
  const out = new Int16Array(input.length);
  for (let i = 0; i < input.length; i++) {
    const s = Math.max(-1, Math.min(1, input[i]));
    out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  return out;
}

export function concatFloat(chunks: Float32Array[]): Float32Array {
  const total = chunks.reduce((n, c) => n + c.length, 0);
  const out = new Float32Array(total);
  let off = 0;
  for (const c of chunks) { out.set(c, off); off += c.length; }
  return out;
}

/** Index to cut at: the quietest 300 ms window in the last SEARCH_SECONDS of the samples (rate in Hz). */
export function quietCut(samples: Float32Array, rate: number): number {
  const win = Math.floor(rate * 0.3);
  const hop = Math.max(1, Math.floor(win / 2));
  const from = Math.max(0, samples.length - Math.floor(rate * SEARCH_SECONDS));
  let best = samples.length, bestEnergy = Infinity;
  for (let s = from; s + win <= samples.length; s += hop) {
    let e = 0;
    for (let i = s; i < s + win; i++) e += samples[i] * samples[i];
    if (e < bestEnergy) { bestEnergy = e; best = s + hop; }
  }
  return best;
}

/** Records the mic. Calls onSegment for each finished segment while recording; stop() returns the last part. */
export class PcmRecorder {
  private ctx: AudioContext | null = null;
  private stream: MediaStream | null = null;
  private node: ScriptProcessorNode | null = null;
  private pending: Float32Array[] = [];
  private pendingLen = 0;
  private rate = 16000;
  onSegment: ((pcm: Uint8Array) => void) | null = null;

  async start(): Promise<void> {
    // Create the context inside the tap, before the permission wait: a context created after an await can start
    // suspended on a phone, and then records silence.
    const Ctx = window.AudioContext ?? (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    this.ctx = new Ctx();
    this.rate = this.ctx.sampleRate;
    this.stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
    if (this.ctx.state === 'suspended') await this.ctx.resume();
    const src = this.ctx.createMediaStreamSource(this.stream);
    this.node = this.ctx.createScriptProcessor(4096, 1, 1);
    this.node.onaudioprocess = (e) => {
      const block = new Float32Array(e.inputBuffer.getChannelData(0));
      this.pending.push(block);
      this.pendingLen += block.length;
      if (this.pendingLen >= SEGMENT_SECONDS * this.rate) this.cutSegment();
    };
    src.connect(this.node);
    this.node.connect(this.ctx.destination);
  }

  private cutSegment(): void {
    const all = concatFloat(this.pending);
    const cut = quietCut(all, this.rate);
    this.emit(all.subarray(0, cut));
    const rest = all.slice(cut);
    this.pending = [rest];
    this.pendingLen = rest.length;
  }

  private emit(samples: Float32Array): void {
    if (samples.length === 0) return;
    const pcm = floatToPcm16(downsampleTo16k(samples, this.rate));
    this.onSegment?.(new Uint8Array(pcm.buffer));
  }

  /** Stops recording and returns the audio after the last segment (16 kHz PCM bytes, may be empty). */
  async stop(): Promise<Uint8Array> {
    this.node?.disconnect();
    this.stream?.getTracks().forEach((t) => t.stop());
    await this.ctx?.close();
    const tail = concatFloat(this.pending);
    this.pending = [];
    this.pendingLen = 0;
    const pcm = floatToPcm16(downsampleTo16k(tail, this.rate));
    return new Uint8Array(pcm.buffer);
  }
}
