// OWNER: M4. M4-09: Leaflet + OSM tiles; 1 km segments coloured by gap_min.
import { useEffect } from 'react';
import { MapContainer, Polyline, TileLayer, Tooltip, useMap } from 'react-leaflet';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import type { GapFeature, Stretch } from '../../../../../contracts/api.types';
import { NO_HOSPITAL, binFor } from './gapMath';

function Fit({ features, focus }: { features: GapFeature[]; focus: Stretch | null }) {
  const map = useMap();
  useEffect(() => {
    const sel = focus ? features.filter((f) => f.properties.dir === focus.dir && f.properties.km >= focus.km_from && f.properties.km < focus.km_to) : features;
    const pts = sel.flatMap((f) => f.geometry.coordinates.map(([lon, lat]) => [lat, lon] as [number, number]));
    if (pts.length) map.fitBounds(L.latLngBounds(pts), { padding: [40, 40], maxZoom: 14 });
  }, [features, focus, map]);
  return null;
}

export function GapMap({ features, focus }: { features: GapFeature[]; focus: Stretch | null }) {
  return (
    <MapContainer center={[12.95, 80.06]} zoom={10} className="map" scrollWheelZoom aria-label="Gap map">
      <TileLayer attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' url="https://tile.openstreetmap.org/{z}/{x}/{y}.png" />
      <Fit features={features} focus={focus} />
      {features.map((f) => {
        const p = f.properties, bin = binFor(p.gap_min);
        const inFocus = focus && p.dir === focus.dir && p.km >= focus.km_from && p.km < focus.km_to;
        return (
          <Polyline key={p.point_id + p.category + p.period} positions={f.geometry.coordinates.map(([lon, lat]) => [lat, lon] as [number, number])}
            pathOptions={{ color: bin?.color ?? NO_HOSPITAL.color, weight: inFocus ? 10 : 6, opacity: 0.95, dashArray: bin ? undefined : '3 8' }}>
            <Tooltip sticky>
              <strong>Km {p.km} · {p.dir === 'F' ? 'Forward (increasing km)' : 'Reverse (decreasing km)'}</strong><br />
              {p.gap_min === null ? NO_HOSPITAL.label : <>Extra time: <b>{p.gap_min} min</b></>}<br />
              Nearest emergency: {p.emergency_id} ({p.emergency_min} min)<br />
              {p.suitable_id ? <>Suitable: {p.suitable_id} ({p.suitable_min} min)</> : null}
              {p.black_spot ? <><br />Black spot: {p.black_spot}</> : null}
            </Tooltip>
          </Polyline>
        );
      })}
    </MapContainer>
  );
}
