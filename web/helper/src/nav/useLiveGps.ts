// Live GPS for navigation. Starts only while `enabled` (navigation open) and stops on disable or unmount.
// Raw coordinates stay in memory: nothing here logs or sends them.
import { useEffect, useState } from 'react';

export type GpsStatus = 'idle' | 'acquiring' | 'tracking' | 'denied' | 'unavailable' | 'error';
export type GpsPermission = 'granted' | 'denied' | 'prompt' | 'unknown';

export interface GpsFix { lat: number; lon: number; accuracyM: number; at: number }

export interface LiveGps {
  fix: GpsFix | null;
  status: GpsStatus;
  permission: GpsPermission;
  lastFixAt: number | null;
  accuracyM: number | null;
  /** The last fix is older than GPS_STALE_MS. */
  stale: boolean;
  /** The last fix is less accurate than GPS_ACCURACY_WARN_M. */
  accuracyWarning: boolean;
}

export const GPS_STALE_MS = 15_000;
export const GPS_ACCURACY_WARN_M = 50;
export const GPS_TIMEOUT_MS = 15_000;

export const GPS_OPTIONS: PositionOptions = { enableHighAccuracy: true, maximumAge: 0, timeout: GPS_TIMEOUT_MS };

interface Core { fix: GpsFix | null; status: GpsStatus; permission: GpsPermission }
const IDLE: Core = { fix: null, status: 'idle', permission: 'unknown' };

export function useLiveGps(enabled: boolean): LiveGps {
  const [core, setCore] = useState<Core>(IDLE);
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (!enabled) {
      setCore((c) => ({ ...c, fix: null, status: 'idle' }));
      return;
    }
    const geo: Geolocation | undefined = typeof navigator !== 'undefined' ? navigator.geolocation : undefined;
    if (!geo) {
      setCore((c) => ({ ...c, status: 'unavailable' }));
      return;
    }
    let active = true;
    let permStatus: PermissionStatus | null = null;
    setCore((c) => ({ ...c, status: 'acquiring' }));

    const onFix = (p: GeolocationPosition) => {
      if (!active) return;
      const t = Date.now();
      setNow(t);
      setCore((c) => ({
        ...c,
        status: 'tracking',
        fix: { lat: p.coords.latitude, lon: p.coords.longitude, accuracyM: p.coords.accuracy, at: t },
      }));
    };
    const onError = (e: GeolocationPositionError) => {
      if (!active) return;
      if (e.code === 1) setCore((c) => ({ ...c, status: 'denied', permission: 'denied' }));
      else if (e.code === 2) setCore((c) => ({ ...c, status: 'unavailable' }));
      else setCore((c) => ({ ...c, status: 'error' }));
    };

    // Initial acquisition, then continuous watch. The watch also delivers the first fix if this one is slow.
    geo.getCurrentPosition(onFix, onError, GPS_OPTIONS);
    const watchId = geo.watchPosition(onFix, onError, GPS_OPTIONS);

    // Permission can be revoked mid-trip; reflect that as a denied status.
    const perms = typeof navigator !== 'undefined' ? navigator.permissions : undefined;
    perms?.query({ name: 'geolocation' as PermissionName }).then((ps) => {
      if (!active) return;
      permStatus = ps;
      const apply = () => {
        if (!active) return;
        if (ps.state === 'denied') setCore((c) => ({ ...c, status: 'denied', permission: 'denied' }));
        else setCore((c) => ({ ...c, permission: ps.state }));
      };
      apply();
      ps.onchange = apply;
    }).catch(() => { /* Permissions API not supported for geolocation: rely on watch errors */ });

    return () => {
      active = false;
      geo.clearWatch(watchId);
      if (permStatus) permStatus.onchange = null;
    };
  }, [enabled]);

  useEffect(() => {
    if (!enabled || core.fix === null) return;
    const id = setInterval(() => setNow(Date.now()), 1_000);
    return () => clearInterval(id);
  }, [enabled, core.fix]);

  const fix = core.fix;
  return {
    fix,
    status: core.status,
    permission: core.permission,
    lastFixAt: fix ? fix.at : null,
    accuracyM: fix ? fix.accuracyM : null,
    stale: fix !== null && now - fix.at > GPS_STALE_MS,
    accuracyWarning: fix !== null && fix.accuracyM > GPS_ACCURACY_WARN_M,
  };
}
