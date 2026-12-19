// Live navigation (spec screen 5, workflow steps 21-26). Full-bleed map, bottom sheet, Call 108 (Emergency).
// Tracking runs only while this screen is mounted. The ETA is red only for a road route; otherwise "ETA unavailable".
import { useEffect, useState } from 'react';
import { NavigationMap } from '../nav/NavigationMap';
import { NavigationControls } from '../nav/NavigationControls';
import { DestinationPanel, type PanelAction } from '../nav/DestinationPanel';
import { BottomSheet } from '../nav/BottomSheet';
import { navT } from '../nav/strings';
import { useLiveGps } from '../nav/useLiveGps';
import { useNavigation } from '../nav/useNavigation';
import type { HospitalMarkerProps } from '../nav/HospitalMarkers';
import { Shell } from '../components/Shell';
import { PillButton } from '../components/PillButton';
import { Chip } from '../components/Chip';
import { EvidenceChip } from '../components/Evidence';
import { IconBack } from '../components/Icons';
import { useCallSimulation } from '../components/CallSimulation';
import { navLangOf, useLang, useT } from '../i18n';
import { evidenceForVerification } from '../lib/evidence';
import { formatTime } from '../lib/time';
import type { Advice } from '../app/workflow';
import { ADVISOR_KEYS } from './WayTwo';

export interface NavTarget { id: string; name: string; lat: number; lon: number; verification?: string }

export function LiveNavigationScreen({ destination, origin, backups, advice, onStop, onReport }: {
  destination: NavTarget; origin: { lat: number; lon: number } | null; backups: NavTarget[]; advice: Advice | null;
  onStop: () => void; onReport: () => void;
}) {
  const t = useT(); const lang = useLang(); const nl = navLangOf(lang); const call = useCallSimulation();
  const gps = useLiveGps(true);
  const fix = gps.fix;
  const nav = useNavigation({ origin, position: fix ? { lat: fix.lat, lon: fix.lon, at: fix.at } : null, enabled: true });
  const { setDestination } = nav;
  const [recentred, setRecentred] = useState(true);
  const [panel, setPanel] = useState<PanelAction>('route');

  useEffect(() => { setDestination({ lat: destination.lat, lon: destination.lon, name: destination.name }); }, [destination.lat, destination.lon, destination.name, setDestination]);

  const markers: HospitalMarkerProps[] = backups.map((b) => ({ id: b.id, name: b.name, lat: b.lat, lon: b.lon, role: 'backup' }));
  const lastFixAgeS = gps.lastFixAt !== null ? (Date.now() - gps.lastFixAt) / 1000 : null;
  const etaValue = nav.etaSeconds !== null ? { seconds: nav.etaSeconds, road: nav.distanceIsRoad } : null;

  const onAction = (a: PanelAction) => {
    if (a === 'route') { setRecentred(true); setPanel('route'); }
    else if (a === 'hospital') setPanel('hospital');
    else onReport();
  };

  return (
    <Shell screen="NAV" fullBleed>
      <div className="gh-nav-screen">
        <div className="gh-nav-map" data-testid="nav-map">
          <NavigationMap
            userPosition={fix ? { lat: fix.lat, lon: fix.lon, accuracyM: fix.accuracyM } : null}
            incidentOrigin={origin}
            destination={{ lat: destination.lat, lon: destination.lon, name: destination.name }}
            route={nav.route ? { coordinates: nav.route.result.coordinates, engine: nav.route.result.engine } : null}
            recentred={recentred}
            onRecenter={() => setRecentred(true)}
            onUserInteraction={() => setRecentred(false)}
            hospitals={markers}
            lang={nl}
          />
          <button type="button" className="gh-icon-button" aria-label={t('common.back')} data-testid="nav-back" onClick={onStop}
            style={{ position: 'absolute', top: 12, left: 16, zIndex: 1001 }}><IconBack /></button>
          {/* Status strip stays on the map so warnings show when the sheet is collapsed (workflow step 24). */}
          <div className="gh-nav-status" data-testid="nav-status">
            <NavigationControls lang={nl} gpsStatus={gps.status} permission={gps.permission} stale={gps.stale} accuracyM={gps.accuracyM}
              accuracyWarning={gps.accuracyWarning} lastFixAgeS={lastFixAgeS} offlineFallback={nav.offlineFallback}
              routeIsMock={nav.route?.result.engine === 'mock'} rerouting={nav.rerouting} />
          </div>
        </div>
        <BottomSheet label={destination.name} testId="nav-sheet" labels={{ expand: navT(nl, 'sheetExpand'), collapse: navT(nl, 'sheetCollapse') }}>
          {({ expanded }) => (
            <div className="gh-sheet__body" style={{ paddingTop: 0 }}>
              <DestinationPanel lang={nl} destinationName={destination.name} eta={etaValue} distanceM={nav.distanceM}
                distanceIsRoad={nav.distanceIsRoad} activeAction={panel} onAction={onAction} showActions={expanded} />
              {expanded && panel === 'hospital' && (
                <section className="gh-card" data-testid="nav-hospital-info" style={{ padding: 14 }}>
                  <span style={{ fontWeight: 600 }}>{destination.name}</span>
                  <span style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                    <EvidenceChip kind={evidenceForVerification(destination.verification)} />
                    <Chip tone="demo">{t('evidence.demo')}</Chip>
                  </span>
                  {advice && <span className="gh-small">{t('nav.hospitalAdvice', { who: t(ADVISOR_KEYS[advice.advisor]), time: formatTime(advice.at, lang) })}</span>}
                </section>
              )}
              {expanded && (
                <div style={{ paddingTop: 4 }}>
                  <PillButton variant="red" data-testid="nav-call-108" onClick={() => call({ kind: '108' })}>{t('nav.call108')}</PillButton>
                </div>
              )}
            </div>
          )}
        </BottomSheet>
      </div>
    </Shell>
  );
}
