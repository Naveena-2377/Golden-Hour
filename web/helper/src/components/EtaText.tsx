// One ETA label for every transport screen. Three states only (lib/eta.ts):
//  - routing road estimate (road = true): red minutes, the only red ETA;
//  - pack-derived time: grey minutes with "Estimate from pack, not live routing";
//  - no usable time: grey "ETA unavailable".
import { etaMinutes, hasSeconds, isRoadEta } from '../lib/eta';
import { useT } from '../i18n';

export function EtaText({ seconds, road = false, compact = false, testId = 'eta' }: {
  seconds: number | null | undefined; road?: boolean; compact?: boolean; testId?: string;
}) {
  const t = useT();
  // Compact rows sit inside a button, so they render spans (phrasing content only).
  const Tag = compact ? 'span' : 'div';
  if (!hasSeconds(seconds)) {
    return <Tag className={compact ? 'gh-eta-inline gh-eta-inline--none' : 'gh-eta gh-eta--unavailable'} data-testid={testId} data-road="false" data-source="none">{t('hospitals.eta')}</Tag>;
  }
  const minutes = t('result.minutes', { n: etaMinutes(seconds) });
  if (isRoadEta({ seconds, road })) {
    return <Tag className={compact ? 'gh-eta-inline gh-eta-inline--road' : 'gh-eta gh-eta--road'} data-testid={testId} data-road="true" data-source="routing">{minutes}</Tag>;
  }
  return (
    <Tag className={compact ? 'gh-eta-inline gh-eta-inline--pack' : 'gh-eta gh-eta--pack'} data-testid={testId} data-road="false" data-source="pack">
      <span>{minutes}</span>
      <span className="gh-eta-pack-note">{t('eta.pack')}</span>
    </Tag>
  );
}
