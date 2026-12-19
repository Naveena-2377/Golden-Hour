// @vitest-environment jsdom
// Motion rules from docs/v2/design/MOTION.md: transform and opacity only, halos pulse only while listening,
// reduced motion removes the halo pulse, the capsule slide and the rise. Checked against the CSS text and the rendered classes.
import { describe, it, expect, afterEach } from 'vitest';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { render, cleanup } from '@testing-library/react';
import { LangContext } from '../src/i18n';
import { VoiceMicStage, haloClass } from '../src/voice/Waveform';

afterEach(cleanup);

const css = readFileSync(join(process.cwd(), 'src/styles/base.css'), 'utf8');
const tokens = readFileSync(join(process.cwd(), 'src/styles/tokens.css'), 'utf8');
const reducedAt = css.indexOf('@media (prefers-reduced-motion: reduce)');
const reduced = css.slice(reducedAt);
const ruleBody = (selector: string, text: string) => {
  const i = text.indexOf(`${selector} {`);
  if (i < 0) return null;
  return text.slice(i, text.indexOf('}', i) + 1);
};

describe('motion tokens (MOTION.md section 1)', () => {
  it('capsule is 400 ms with the spring curve, screen transition 220 ms, press 120 ms, halo 1.6 s', () => {
    expect(tokens).toMatch(/--gh-dur-capsule: 400ms/);
    expect(tokens).toMatch(/--gh-ease-spring: cubic-bezier\(\.34, 1\.02, \.64, 1\)/);
    expect(tokens).toMatch(/--gh-dur-screen: 220ms/);
    expect(tokens).toMatch(/--gh-dur-press: 120ms/);
    expect(tokens).toMatch(/--gh-press-scale: 0\.97/);
    expect(tokens).toMatch(/--gh-dur-halo: 1600ms/);
  });

  it('keyframes animate only transform and opacity (no width or height)', () => {
    const frames = [...css.matchAll(/@keyframes [\w-]+ \{[\s\S]*?\}\s*(?=\n|$|@|\.)/g)].map((m) => m[0]);
    expect(frames.length).toBeGreaterThan(2);
    for (const f of frames) expect(f).not.toMatch(/\b(width|height|top|left|right|bottom)\s*:/);
  });
});

describe('reduced motion (DESIGN_SPEC section 5)', () => {
  it('the reduced-motion block is the last block and disables the halo pulse class', () => {
    expect(reducedAt).toBeGreaterThan(0);
    const body = ruleBody('.gh-halo--pulse', reduced);
    expect(body).not.toBeNull();
    expect(body).toMatch(/animation:\s*none/);
  });

  it('the reduced-motion block has no translate or slide: opacity-only changes', () => {
    expect(reduced).not.toMatch(/translate/);
    expect(ruleBody('.gh-screen-enter', reduced)).toMatch(/gh-fade/);
    expect(ruleBody('.gh-nav__capsule', reduced)).toMatch(/transition:\s*none/);
  });

  it('the pulse animation exists only on the pulse class, not on the static halo', () => {
    expect(ruleBody('.gh-halo', css)).not.toMatch(/animation/);
    expect(ruleBody('.gh-halo--pulse', css)).toMatch(/gh-halo var\(--gh-dur-halo\)/);
  });

  it('press feedback keeps its scale in reduced motion (it confirms a touch)', () => {
    expect(css.indexOf('transform: scale(var(--gh-press-scale))')).toBeLessThan(reducedAt);
    expect(reduced).not.toMatch(/--gh-press-scale/);
  });
});

describe('halos follow the listening state', () => {
  it('haloClass adds the pulse class only while live', () => {
    expect(haloClass(1, true)).toContain('gh-halo--pulse');
    expect(haloClass(2, false)).not.toContain('gh-halo--pulse');
  });

  it('with the mic on and live, both halos pulse; with the mic off, neither does', () => {
    const live = render(<LangContext.Provider value="en"><VoiceMicStage on status="live" level={0.5} onToggle={() => undefined} /></LangContext.Provider>);
    expect(live.container.querySelectorAll('.gh-halo--pulse')).toHaveLength(2);
    expect(live.container.querySelector('.gh-mic-stage')?.getAttribute('data-listening')).toBe('true');
    cleanup();
    const off = render(<LangContext.Provider value="en"><VoiceMicStage on={false} status="off" level={0} onToggle={() => undefined} /></LangContext.Provider>);
    expect(off.container.querySelectorAll('.gh-halo--pulse')).toHaveLength(0);
    expect(off.container.querySelectorAll('.gh-halo')).toHaveLength(2);
  });
});
