// @vitest-environment jsdom
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent, cleanup } from '@testing-library/react';
import { afterEach } from 'vitest';

afterEach(() => cleanup());
import { DestinationPanel } from '../../src/nav/DestinationPanel';
import { NavigationControls } from '../../src/nav/NavigationControls';

describe('DestinationPanel', () => {
  it('shows a road ETA in red', () => {
    render(<DestinationPanel lang="en" destinationName="Hospital A" eta={{ seconds: 720, road: true }} distanceM={5800} distanceIsRoad />);
    const eta = screen.getByTestId('nav-eta');
    expect(eta.textContent).toBe('12 min');
    expect(getComputedStyle(eta).color).toBe('rgb(221, 0, 0)');
    expect(screen.getByTestId('nav-distance').textContent).toContain('5.8 km');
    expect(screen.getByText('To Hospital A')).toBeTruthy();
  });

  it('shows "ETA unavailable" and never a time when the value is not a road estimate', () => {
    render(<DestinationPanel lang="en" destinationName="Hospital A" eta={null} distanceM={5800} distanceIsRoad={false} />);
    expect(screen.getByText('ETA unavailable')).toBeTruthy();
    expect(screen.queryByText(/\d+ min/)).toBeNull();
    expect(screen.getByTestId('nav-distance').textContent).toContain('straight line');
  });

  it('shows "Route unavailable" beside "ETA unavailable" when no road route exists', () => {
    render(<DestinationPanel lang="en" destinationName="Hospital A" eta={null} distanceM={5800} distanceIsRoad={false} routeUnavailable />);
    expect(screen.getByText('Route unavailable')).toBeTruthy();
    expect(screen.getByText('ETA unavailable')).toBeTruthy();
  });

  it('a value marked as not road is never shown in red even if provided', () => {
    render(<DestinationPanel lang="en" destinationName="Hospital A" eta={{ seconds: 720, road: false }} distanceM={null} distanceIsRoad={false} />);
    expect(screen.getByText('ETA unavailable')).toBeTruthy();
  });

  it('renders the three action buttons and reports the press', () => {
    const onAction = vi.fn();
    render(<DestinationPanel lang="en" destinationName="Hospital A" eta={null} distanceM={null} distanceIsRoad={false} activeAction="route" onAction={onAction} />);
    fireEvent.click(screen.getByRole('button', { name: 'Hospital' }));
    expect(onAction).toHaveBeenCalledWith('hospital');
    expect(screen.getByRole('button', { name: 'Route' }).getAttribute('aria-pressed')).toBe('true');
  });
});

describe('NavigationControls', () => {
  const idle = { lang: 'en' as const, gpsStatus: 'tracking' as const, permission: 'granted' as const, stale: false, accuracyM: 12, accuracyWarning: false, lastFixAgeS: 2, offlineFallback: false, routeUnavailable: false, rerouting: false };

  it('shows the stale GPS banner text', () => {
    render(<NavigationControls {...idle} stale lastFixAgeS={16} />);
    expect(screen.getByText('Location is old — check GPS')).toBeTruthy();
  });

  it('shows the offline banner when the last route is shown from cache', () => {
    render(<NavigationControls {...idle} offlineFallback />);
    expect(screen.getByText('No network: showing last route')).toBeTruthy();
  });

  it('shows the route unavailable banner, with no ETA', () => {
    render(<NavigationControls {...idle} routeUnavailable />);
    expect(screen.getByText(/^Route unavailable: no road route/)).toBeTruthy();
    expect(screen.queryByText(/MOCK/)).toBeNull();
  });

  it('shows no banner when everything is fine', () => {
    render(<NavigationControls {...idle} />);
    expect(screen.queryByRole('status')).toBeNull();
  });
});
