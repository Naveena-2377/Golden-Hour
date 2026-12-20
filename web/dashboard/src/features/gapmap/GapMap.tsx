// OWNER: M4. M4-09: Leaflet + OSM tiles; 1 km segments coloured by gap_min. Map fits to the data bounds; segments are clickable.
import { useEffect, useMemo } from 'react';
import { MapContainer, Polyline, TileLayer, Tooltip, useMap } from 'react-leaflet';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import type { Dir, GapFeature } from '../../../../../contracts/api.types';
import { NO_HOSPITAL, binFor } from './gapMath';

/** A focused km range in one direction (same shape as a Stretch's range). */
export interface FocusRange { dir: Dir; km_from: number; km_to: number }
export const inRange = (f: GapFeature, r: FocusRange | null): boolean => !!r && f.properties.dir === r.dir && f.properties.km >= r.km_from && f.properties.km < r.km_to;
export const sameRange = (a: FocusRange | null, b: FocusRange | null): boolean => !!a && !!b && a.dir === b.dir && a.km_from === b.km_from && a.km_to === b.km_to;

const boundsOf = (features: GapFeature[]): L.LatLngBounds | null => {
  const pts = features.flatMap((f) => f.geometry.coordinates.map(([lon, lat]) => [lat, lon] as [number, number]));
  return pts.length ? L.latLngBounds(pts) : null;
};

function Fit({ features, focus }: { features: GapFeature[]; focus: FocusRange | null }) {
  const map = useMap();
  useEffect(() => {
    const b = boundsOf(focus ? features.filter((f) => inRange(f, focus)) : features);
    if (b) map.fitBounds(b, { padding: [40, 40], maxZoom: 14 });
  }, [features, focus, map]);
  return null;
}

export function GapMap({ features, focus, onSegmentClick }: { features: GapFeature[]; focus: FocusRange | null; onSegmentClick: (f: GapFeature) => void }) {
  // Initial view is the bounds of the data (no hard-coded centre). Fit() keeps it in sync on filter/focus changes.
  const initial = useMemo(() => boundsOf(features), [features]);
  if (!initial) return null;
  return (
    <MapContainer bounds={initial} boundsOptions={{ padding: [40, 40], maxZoom: 14 }} className="map" scrollWheelZoom aria-label="Gap map">
      <TileLayer attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' url="https://tile.openstreetmap.org/{z}/{x}/{y}.png" />
      <Fit features={features} focus={focus} />
      {features.map((f) => {
        const p = f.properties, bin = binFor(p.gap_min);
        const on = inRange(f, focus);
        return (
          <Polyline key={p.dir + p.point_id + p.category + p.period} positions={f.geometry.coordinates.map(([lon, lat]) => [lat, lon] as [number, number])}
            eventHandlers={{ click: () => onSegmentClick(f) }}
            pathOptions={{ color: bin?.color ?? NO_HOSPITAL.color, weight: on ? 10 : 6, opacity: 0.95, dashArray: bin ? undefined : '2 6' }}>
            <Tooltip sticky>
              <strong>Km {p.km} · {p.dir === 'F' ? 'Forward (increasing km)' : 'Reverse (decreasing km)'}</strong><br />
              {p.gap_min === null ? NO_HOSPITAL.label : <>Extra time: <b>{p.gap_min} min</b></>}<br />
              Nearest emergency: {p.emergency_id} ({p.emergency_min} min)<br />
              {p.suitable_id ? <>Suitable: {p.suitable_id} ({p.suitable_min} min)</> : null}
              {p.black_spot ? <><br />Black spot: {p.black_spot}</> : null}
              <br /><em>Click to focus this stretch</em>
            </Tooltip>
          </Polyline>
        );
      })}
    </MapContainer>
  );
}
