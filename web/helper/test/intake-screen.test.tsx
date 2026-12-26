// @vitest-environment jsdom
// The intake screen with the server mocked: a typed sentence goes to the turn route, and the reply, the facts and the
// engine answers come back and are shown or applied. Without a server the tap buttons still work.
import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, fireEvent, cleanup } from '@testing-library/react';
import type { Answers } from 'engine';
import { IntakeScreen } from '../src/intake/IntakeScreen';
import { LangContext } from '../src/i18n';
import { CallSimulationProvider } from '../src/components/CallSimulation';

const turn = {
  reply: 'Is the person awake and responding?', extracted: [{ id: 'head_impact', value: 'yes', from_text: 'hit his head' }],
  signs: [], next_question: 'awake', options: ['yes', 'no', 'unsure'], urgent_108: false, ready_for_hospitals: false, dropped: 0,
};

function renderScreen(answers: Answers, onAnswer = vi.fn(), onFacts = vi.fn()) {
  render(<LangContext.Provider value="en"><CallSimulationProvider onCall={() => {}}>
    <IntakeScreen answers={answers} facts={{}} onAnswer={onAnswer} onFacts={onFacts} onBack={() => {}} />
  </CallSimulationProvider></LangContext.Provider>);
  return { onAnswer, onFacts };
}

vi.mock('../src/lib/api', () => ({ API_BASE: 'http://server.test', SERVER_MODE: true, apiUrl: (p: string) => p }));

describe('intake screen', () => {
  afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

  it('sends typed words to the turn route and shows the reply', async () => {
    const fetchMock = vi.fn(async (url: string) => {
      if (String(url).endsWith('/v2/intake/speak')) return new Response(null, { status: 503 });
      return new Response(JSON.stringify(turn), { status: 200 });
    });
    vi.stubGlobal('fetch', fetchMock);
    const { onAnswer, onFacts } = renderScreen({});
    fireEvent.change(screen.getByTestId('intake-text'), { target: { value: 'a man fell and hit his head' } });
    fireEvent.click(screen.getByTestId('intake-send'));
    expect((await screen.findAllByText('Is the person awake and responding?')).length).toBeGreaterThan(0);
    const call = fetchMock.mock.calls.find((c) => String(c[0]).endsWith('/v2/intake/turn'));
    expect(call).toBeTruthy();
    const body = JSON.parse(String((call![1] as RequestInit).body));
    expect(body.transcript).toBe('a man fell and hit his head');
    expect(body.language).toBe('en');
    expect(onFacts).toHaveBeenCalledWith({ head_impact: 'yes' });
    expect(onAnswer).not.toHaveBeenCalled();
  });

  it('shows the core question from the engine and answers it by tap', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(turn), { status: 200 })));
    const { onAnswer } = renderScreen({ casualties: 'one' });
    expect(screen.getByTestId('question-title').textContent).toMatch(/awake/i);
    fireEvent.click(screen.getByTestId('answer-no'));
    expect(onAnswer.mock.calls.some((c) => c[0] === 'awake' && c[1] === 'no')).toBe(true);
  });

  it('speaks spoken_ta in Tamil, not in the Tanglish language code', async () => {
    const taTurn = { ...turn, reply: 'Tanglish reply', spoken_ta: 'தமிழ் பதில்' };
    const speakBodies: { text: string; language: string }[] = [];
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      if (String(url).endsWith('/v2/intake/turn')) return new Response(JSON.stringify(taTurn), { status: 200 });
      if (String(url).endsWith('/v2/intake/speak')) {
        speakBodies.push(JSON.parse(String(init?.body)));
        return new Response(null, { status: 503 });
      }
      return new Response(null, { status: 503 });
    }));
    renderScreen({});
    fireEvent.change(screen.getByTestId('intake-text'), { target: { value: 'enakku pain' } });
    fireEvent.click(screen.getByTestId('intake-send'));
    await screen.findAllByText('Tanglish reply');
    await vi.waitFor(() => {
      expect(speakBodies.some((b) => b.text === 'தமிழ் பதில்' && b.language === 'ta')).toBe(true);
    });
  });

  it('keeps working with taps when the server is down', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new Error('offline'); }));
    const { onAnswer } = renderScreen({ casualties: 'one' });
    fireEvent.click(screen.getByTestId('answer-yes'));
    expect(await screen.findByTestId('intake-offline')).toBeTruthy();
    expect(onAnswer.mock.calls.some((c) => c[0] === 'awake' && c[1] === 'yes')).toBe(true);
  });
});
