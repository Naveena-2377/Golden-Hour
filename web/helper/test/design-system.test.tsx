// @vitest-environment jsdom
// Design system: bottom navigation, emergency bar and the call-simulation popup.
import { describe, it, expect, afterEach } from 'vitest';
import { render, screen, fireEvent, cleanup, within } from '@testing-library/react';
import { LangContext } from '../src/i18n';
import { BottomNav } from '../src/components/BottomNav';
import { CallSimulationProvider } from '../src/components/CallSimulation';
import { EmergencyBar } from '../src/components/EmergencyBar';
import { Shell } from '../src/components/Shell';

afterEach(cleanup);

const SIM_108 = 'This is a simulation. Calling 108 will connect to the real emergency service once Golden Hour is scalable and authorised.';

describe('bottom navigation', () => {
  it('renders four items and exactly one active item', () => {
    render(<LangContext.Provider value="en"><BottomNav active="map" onSelect={() => {}} /></LangContext.Provider>);
    const nav = screen.getByTestId('bottom-nav');
    const items = within(nav).getAllByRole('listitem');
    expect(items).toHaveLength(4);
    const current = within(nav).getAllByRole('button').filter((b) => b.getAttribute('aria-current') === 'page');
    expect(current).toHaveLength(1);
    expect(current[0].getAttribute('data-testid')).toBe('nav-map');
    expect(screen.getByTestId('nav-capsule').className).toContain('gh-nav__capsule');
  });

  it('reports the tapped tab', () => {
    const picked: string[] = [];
    render(<LangContext.Provider value="en"><BottomNav active="home" onSelect={(t) => picked.push(t)} /></LangContext.Provider>);
    fireEvent.click(screen.getByTestId('nav-profile'));
    expect(picked).toEqual(['profile']);
  });
});

describe('call simulation', () => {
  it('Call 108 opens the exact simulation text and never a tel: link', () => {
    render(<LangContext.Provider value="en"><CallSimulationProvider><EmergencyBar /></CallSimulationProvider></LangContext.Provider>);
    const btn = screen.getByTestId('call-108');
    expect(btn.tagName).toBe('BUTTON');
    expect(btn.closest('a')).toBeNull();
    fireEvent.click(btn);
    expect(screen.getByTestId('sim-dialog')).toBeTruthy();
    expect(screen.getByTestId('sim-text').textContent).toBe(SIM_108);
  });

  it('Understood closes the popup', () => {
    render(<LangContext.Provider value="en"><CallSimulationProvider><EmergencyBar /></CallSimulationProvider></LangContext.Provider>);
    fireEvent.click(screen.getByTestId('call-112'));
    expect(screen.getByTestId('sim-dialog')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Understood' }));
    expect(screen.queryByTestId('sim-dialog')).toBeNull();
  });

  it('every screen shell carries Call 108 and the DEMO chip', () => {
    render(<LangContext.Provider value="en"><CallSimulationProvider><Shell screen="TEST"><p>body</p></Shell></CallSimulationProvider></LangContext.Provider>);
    expect(screen.getByTestId('call-108')).toBeTruthy();
    expect(screen.getByTestId('demo-banner').textContent).toBe('DEMO');
  });
});
