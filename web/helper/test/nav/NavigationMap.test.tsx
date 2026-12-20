// @vitest-environment jsdom
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent, cleanup } from '@testing-library/react';
import { afterEach } from 'vitest';

afterEach(() => cleanup());

// Leaflet picks SVG or canvas when it loads, by checking createSVGRect. jsdom lacks it, so provide a stub
// before Leaflet is imported. Test-only; the app runs in real browsers.
vi.hoisted(() => {
  const proto = (globalThis as { SVGElement?: { prototype: Record<string, unknown> } }).SVGElement?.prototype;
  if (proto && !proto.createSVGRect) proto.createSVGRect = () => ({ x: 0, y: 0, width: 0, height: 0 });
});

import { NavigationMap, type NavigationMapProps } from '../../src/nav/NavigationMap';

const base: NavigationMapProps = {
  userPosition: { lat: 12.9, lon: 80.0, accuracyM: 20 },
  incidentOrigin: { lat: 12.89, lon: 79.99 },
  destination: { lat: 12.95, lon: 80.05, name: 'Chengalpattu Government Hospital' },
  route: { coordinates: [[80.0, 12.9], [80.02, 12.92], [80.05, 12.95]], engine: 'osrm' },
  recentred: true,
  onRecenter: () => {},
  onUserInteraction: () => {},
};

describe('NavigationMap', () => {
  it('renders the Leaflet map with no tile or container filter from our code', () => {
    const { container } = render(<NavigationMap {...base} />);
    expect(container.querySelector('.leaflet-container')).not.toBeNull();
    // No inline filter anywhere in the rendered tree (tiles are unmodified OSM raster).
    expect(container.querySelectorAll('[style*="filter"]')).toHaveLength(0);
    const map = container.querySelector('.leaflet-container') as HTMLElement;
    expect(map.style.filter).toBe('');
    const computed = getComputedStyle(map).filter;
    expect(computed === '' || computed === 'none').toBe(true);
  });

  it('keeps the Leaflet attribution visible with OpenStreetMap credit', () => {
    const { container } = render(<NavigationMap {...base} />);
    const attr = container.querySelector('.leaflet-control-attribution');
    expect(attr).not.toBeNull();
    expect(attr!.textContent).toContain('OpenStreetMap');
  });

  it('draws the route in #222222 at 6 px with round caps', () => {
    const { container } = render(<NavigationMap {...base} />);
    const path = container.querySelector('path[stroke="#222222"]');
    expect(path).not.toBeNull();
    expect(path!.getAttribute('stroke-width')).toBe('6');
    expect(path!.getAttribute('stroke-linecap')).toBe('round');
  });

  it('draws no route line when the route is unavailable', () => {
    const { container } = render(<NavigationMap {...base} route={{ coordinates: [], engine: 'unavailable' }} />);
    expect(container.querySelector('path[stroke="#222222"]')).toBeNull();
    expect(screen.queryByText(/MOCK/)).toBeNull();
  });

  it('draws no route line when no route is given', () => {
    const { container } = render(<NavigationMap {...base} route={null} />);
    expect(container.querySelector('path[stroke="#222222"]')).toBeNull();
  });

  it('recenter button calls onRecenter', () => {
    const onRecenter = vi.fn();
    render(<NavigationMap {...base} recentred={false} onRecenter={onRecenter} />);
    fireEvent.click(screen.getByRole('button', { name: 'Recenter map' }));
    expect(onRecenter).toHaveBeenCalledTimes(1);
  });
});
