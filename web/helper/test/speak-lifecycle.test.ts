// @vitest-environment jsdom
// Speech lifecycle: a stream that fails after audio started must not replay the reply, a failed prefetch must fall
// back to the stream, and stopSpeech must cancel browser speech and keep the right voice language.
import { describe, it, expect, vi, afterEach } from 'vitest';
import { browserSpeak, prefetchSpeech, speakReply, stopSpeech } from '../src/intake/speak';

vi.mock('../src/lib/api', () => ({ API_BASE: 'http://server.test', SERVER_MODE: true }));

class FakeSource {
  buffer: unknown = null;
  connect() { /* no-op */ }
  start() { /* no-op */ }
  stop() { /* no-op */ }
}

class FakeCtx {
  state = 'running';
  currentTime = 0;
  destination = {};
  createBuffer(_channels: number, length: number, rate: number) {
    return { duration: length / rate, copyToChannel() { /* no-op */ } };
  }
  createBufferSource() { return new FakeSource(); }
  resume() { return Promise.resolve(); }
}

function streamOf(chunks: Uint8Array[], failAfterChunks = false): ReadableStream<Uint8Array> {
  let index = 0;
  return new ReadableStream<Uint8Array>({
    pull(controller) {
      if (index < chunks.length) { controller.enqueue(chunks[index++]); return; }
      if (failAfterChunks) { controller.error(new Error('network')); return; }
      controller.close();
    },
  });
}

describe('speak lifecycle', () => {
  afterEach(() => {
    stopSpeech();
    vi.unstubAllGlobals();
    delete (window as unknown as { __ghSpeech?: unknown }).__ghSpeech;
  });

  it('does not replay a reply after the stream fails mid-audio', async () => {
    vi.stubGlobal('AudioContext', FakeCtx);
    const fetchMock = vi.fn(async (url: string) => {
      if (String(url).endsWith('/v2/intake/speak-stream')) {
        return new Response(streamOf([new Uint8Array([1, 0, 2, 0])], true), { status: 200 });
      }
      return new Response(null, { status: 503 });
    });
    vi.stubGlobal('fetch', fetchMock);
    await speakReply('hello', 'en');
    const urls = fetchMock.mock.calls.map((c) => String(c[0]));
    expect(urls.filter((u) => u.endsWith('/v2/intake/speak-stream'))).toHaveLength(1);
    expect(urls.some((u) => u.endsWith('/v2/intake/speak'))).toBe(false);
    expect((window as unknown as { __ghSpeech: { stream: number; wav: number; browser: number } }).__ghSpeech)
      .toMatchObject({ stream: 1, wav: 0, browser: 0 });
  });

  it('tries the stream when the prefetched WAV failed', async () => {
    vi.stubGlobal('AudioContext', FakeCtx);
    const fetchMock = vi.fn(async (url: string) => {
      if (String(url).endsWith('/v2/intake/speak-stream')) {
        return new Response(streamOf([new Uint8Array([1, 0, 2, 0])]), { status: 200 });
      }
      return new Response(null, { status: 503 });
    });
    vi.stubGlobal('fetch', fetchMock);
    prefetchSpeech('greeting', 'en');
    await speakReply('greeting', 'en');
    const urls = fetchMock.mock.calls.map((c) => String(c[0]));
    expect(urls.filter((u) => u.endsWith('/v2/intake/speak-stream'))).toHaveLength(1);
    expect((window as unknown as { __ghSpeech: { stream: number; wav: number; browser: number } }).__ghSpeech)
      .toMatchObject({ stream: 1, wav: 0, browser: 0 });
  });

  it('uses en-IN for the Tanglish greeting, ta-IN for Tamil, and stopSpeech cancels browser speech', () => {
    const spoken: SpeechSynthesisUtterance[] = [];
    const synth = {
      paused: false,
      cancel: vi.fn(),
      speak: vi.fn((u: SpeechSynthesisUtterance) => { spoken.push(u); }),
      resume: vi.fn(),
    };
    class FakeUtterance { lang = ''; constructor(public text: string) { /* no-op */ } }
    vi.stubGlobal('SpeechSynthesisUtterance', FakeUtterance);
    Object.defineProperty(window, 'speechSynthesis', { value: synth, configurable: true });

    browserSpeak('Tell me what happened.', 'tg');
    browserSpeak('என்ன நடந்தது', 'ta');
    expect(spoken.map((u) => u.lang)).toEqual(['en-IN', 'ta-IN']);
    stopSpeech();
    expect(synth.cancel).toHaveBeenCalled();
  });
});
