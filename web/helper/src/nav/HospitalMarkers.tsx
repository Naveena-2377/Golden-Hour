// Small circle markers for hospitals on the navigation map. Must render inside a react-leaflet MapContainer.
// Primary is filled black with a white ring. Backup is white with a black ring. Red is not used here.
import { CircleMarker, Tooltip } from 'react-leaflet';

export interface HospitalMarkerProps {
  id: string;
  name: string;
  lat: number;
  lon: number;
  role: 'primary' | 'backup';
}

export function HospitalMarkers({ hospitals }: { hospitals: HospitalMarkerProps[] }) {
  return (
    <>
      {hospitals.map((h) => {
        const primary = h.role === 'primary';
        return (
          <CircleMarker
            key={h.id}
            center={[h.lat, h.lon]}
            radius={primary ? 7 : 5}
            pathOptions={{
              color: primary ? '#FFFFFF' : '#1B1B1A',
              weight: 2,
              fillColor: primary ? '#1B1B1A' : '#FFFFFF',
              fillOpacity: 1,
            }}
          >
            <Tooltip direction="top">{h.name}</Tooltip>
          </CircleMarker>
        );
      })}
    </>
  );
}
