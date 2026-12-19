// Live navigation map. Standard OpenStreetMap raster tiles, unmodified: no CSS filter, grayscale, invert,
// hue or recolouring anywhere in this file (DESIGN_SPEC section 7). Attribution stays visible.
// Coordinates: route.coordinates are [lon, lat] (GeoJSON). Leaflet wants [lat, lon], converted here.
import { useEffect, useMemo, useRef } from 'react';
import { MapContainer, Marker, Polyline, TileLayer, Tooltip, Circle, CircleMarker, useMap, useMapEvents } from 'react-leaflet';
import { divIcon, latLngBounds, type LatLngExpression, type LatLngTuple } from 'leaflet';
import 'leaflet/dist/leaflet.css';
import { HospitalMarkers, type HospitalMarkerProps } from './HospitalMarkers';
import { navT, type NavLang } from './strings';

export interface NavigationMapProps {
  userPosition: { lat: number; lon: number; accuracyM: number } | null;
  incidentOrigin: { lat: number; lon: number } | null;
  destination: { lat: number; lon: number; name: string } | null;
  route: { coordinates: [number, number][]; engine: 'osrm' | 'mock' } | null;
  /** true: the map follows the user. false: the user has moved the map and the recenter control is active. */
  recentred: boolean;
  onRecenter(): void;
  onUserInteraction(): void;
  /** Optional, additive: backup and primary hospitals as small markers. */
  hospitals?: HospitalMarkerProps[];
  /** Language for the chip, the recenter label and the incident label. Defaults to English. */
  lang?: NavLang;
}

export const OSM_TILE_URL = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
export const OSM_ATTRIBUTION = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';

const ROUTE_STYLE = { color: '#222222', weight: 6, lineCap: 'round', lineJoin: 'round' } as const;
const USER_BLUE = '#1A73E8';
const TAMIL_NADU_CENTRE: LatLngTuple = [11.1, 78.7];

/** First known point to centre on at creation. The map does not re-centre on prop changes by itself. */
function firstCentre(points: ({ lat: number; lon: number } | null)[]): LatLngTuple {
  for (const pt of points) if (pt) return [pt.lat, pt.lon];
  return TAMIL_NADU_CENTRE;
}

const destinationIcon = divIcon({
  className: 'gh-nav-pin',
  iconSize: [28, 36],
  iconAnchor: [14, 36],
  html: '<svg width="28" height="36" viewBox="0 0 28 36" aria-hidden="true"><path d="M14 0C6.3 0 0 6.3 0 14c0 9.8 14 22 14 22s14-12.2 14-22C28 6.3 21.7 0 14 0z" fill="#DB090D"/><circle cx="14" cy="14" r="5" fill="#FFFFFF"/></svg>',
});

/** Keeps the map in step with the user and the route. Reports any gesture the user makes. */
function MapFollower(p: Pick<NavigationMapProps, 'userPosition' | 'route' | 'recentred' | 'onUserInteraction'>) {
  const map = useMap();
  const programmatic = useRef(false);
  const onInteraction = useRef(p.onUserInteraction);
  onInteraction.current = p.onUserInteraction;

  useMapEvents({
    dragstart: () => onInteraction.current(),
    zoomstart: () => { if (!programmatic.current) onInteraction.current(); },
  });

  const hasRoute = p.route !== null;
  const lat = p.userPosition?.lat, lon = p.userPosition?.lon;
  const routeCoords = p.route?.coordinates;

  // Fit route and user together when the map is following and a route appears or recentre is pressed.
  useEffect(() => {
    if (!p.recentred) return;
    const pts: LatLngTuple[] = [];
    if (routeCoords) for (const [x, y] of routeCoords) pts.push([y, x]);
    if (lat !== undefined && lon !== undefined) pts.push([lat, lon]);
    if (pts.length === 0) return;
    programmatic.current = true;
    if (pts.length === 1) map.setView(pts[0], 16, { animate: true });
    else map.fitBounds(latLngBounds(pts), { padding: [48, 48], maxZoom: 17 });
    programmatic.current = false;
  }, [p.recentred, hasRoute, map]);

  // While following, keep the user centred on each fix.
  useEffect(() => {
    if (!p.recentred || lat === undefined || lon === undefined) return;
    map.panTo([lat, lon], { animate: true });
  }, [p.recentred, lat, lon, map]);

  return null;
}

export function NavigationMap(p: NavigationMapProps) {
  const lang = p.lang ?? 'en';
  const routeLatLng = useMemo<LatLngExpression[] | null>(
    () => (p.route ? p.route.coordinates.map(([lon, lat]) => [lat, lon] as LatLngTuple) : null),
    [p.route],
  );
  const initialCentre = firstCentre([p.userPosition, p.incidentOrigin, p.destination]);
  const isMock = p.route?.engine === 'mock';

  return (
    <div style={{ position: 'relative', width: '100%', height: '100%' }}>
      <MapContainer
        center={initialCentre}
        zoom={15}
        zoomControl={false}
        style={{ width: '100%', height: '100%' }}
      >
        <TileLayer url={OSM_TILE_URL} attribution={OSM_ATTRIBUTION} maxZoom={19} />
        <MapFollower userPosition={p.userPosition} route={p.route} recentred={p.recentred} onUserInteraction={p.onUserInteraction} />

        {routeLatLng && <Polyline positions={routeLatLng} pathOptions={ROUTE_STYLE} />}

        {p.incidentOrigin && (
          <CircleMarker center={[p.incidentOrigin.lat, p.incidentOrigin.lon]} radius={6} pathOptions={{ color: '#FFFFFF', weight: 2, fillColor: '#6B6B6B', fillOpacity: 1 }}>
            <Tooltip direction="top">{navT(lang, 'incident')}</Tooltip>
          </CircleMarker>
        )}

        {p.destination && (
          <Marker position={[p.destination.lat, p.destination.lon]} icon={destinationIcon} keyboard={false}>
            <Tooltip direction="top">{p.destination.name}</Tooltip>
          </Marker>
        )}

        {p.userPosition && (
          <>
            <Circle center={[p.userPosition.lat, p.userPosition.lon]} radius={Math.max(1, p.userPosition.accuracyM)} pathOptions={{ color: USER_BLUE, weight: 1, fillColor: USER_BLUE, fillOpacity: 0.12 }} />
            <CircleMarker center={[p.userPosition.lat, p.userPosition.lon]} radius={7} pathOptions={{ color: '#FFFFFF', weight: 2, fillColor: USER_BLUE, fillOpacity: 1 }} />
          </>
        )}

        <HospitalMarkers hospitals={p.hospitals ?? []} />
      </MapContainer>

      {isMock && (
        <div
          role="status"
          data-testid="mock-route-chip"
          style={{ position: 'absolute', top: 12, left: '50%', transform: 'translateX(-50%)', zIndex: 1000, background: '#1B1B1A', color: '#FFFFFF', borderRadius: 999, padding: '6px 14px', fontSize: 13, fontWeight: 700, whiteSpace: 'nowrap' }}
        >
          {navT(lang, 'mockChip')}
        </div>
      )}

      <button
        type="button"
        onClick={p.onRecenter}
        aria-label={navT(lang, 'recenter')}
        aria-pressed={p.recentred}
        style={{ position: 'absolute', right: 16, bottom: 16, zIndex: 1000, width: 44, height: 44, borderRadius: '50%', border: 'none', background: p.recentred ? '#FFFFFF' : '#1B1B1A', color: p.recentred ? '#1B1B1A' : '#FFFFFF', boxShadow: '0 1px 2px rgba(0,0,0,.04), 0 8px 24px rgba(0,0,0,.08)', cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'center' }}
      >
        <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="2">
          <circle cx="12" cy="12" r="7" /><circle cx="12" cy="12" r="2" fill="currentColor" /><path d="M12 1v3M12 20v3M1 12h3M20 12h3" />
        </svg>
      </button>
    </div>
  );
}
