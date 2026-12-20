// Emergency details (spec screen 2): contact status radio rows, accident location (incident location, kept apart from
// the moving location), preferred language, Continue. Contact status decides who the reporter is in the handover.
import { useEffect, useState } from 'react';
import type { Pack, PackPoint } from 'engine';
import { Notice } from '../components/Banner';
import { BigButton } from '../components/BigButton';
import { RadioRow } from '../components/RadioRow';
import { PillButton } from '../components/PillButton';
import { LangSelect } from '../components/LangSelect';
import { Shell } from '../components/Shell';
import { IconBack, IconChevron, IconPin } from '../components/Icons';
import { useLang, useT } from '../i18n';
import { formatDistance, loadPlaces, nearestPlace, type Place } from '../geo/places';
import type { ContactStatus } from '../app/workflow';
import type { Location } from '../app/state';
import { plainDirKey } from '../geo/kmLookup';

const CONTACTS: ContactStatus[] = ['with_patient', 'reporting_for_other', 'not_with_patient'];

export function DetailsScreen({ pack, loc, contact, onContact, onBack, onChangeLocation, onContinue }: {
  pack: Pack; loc: Location; contact: ContactStatus; onContact: (c: ContactStatus) => void;
  onBack: () => void; onChangeLocation: () => void; onContinue: () => void;
}) {
  const t = useT(); const lang = useLang();
  const [places, setPlaces] = useState<Place[]>([]);
  useEffect(() => { let alive = true; loadPlaces().then((p) => { if (alive) setPlaces(p); }); return () => { alive = false; }; }, []);
  const point: PackPoint | undefined = loc.point;
  const where = point && (loc.status === 'FIXED' || loc.status === 'MANUAL')
    ? t('location.where', { hw: pack.corridor.highway, n: point.km, dir: t(plainDirKey(point.dir)) })
    : null;
  const manual = loc.status === 'DENIED' || loc.status === 'INACCURATE';
  // Chrome may have location blocked for this site even when the phone's own Location is on.
  const [perm, setPerm] = useState<PermissionState | null>(null);
  useEffect(() => {
    let alive = true;
    navigator.permissions?.query({ name: 'geolocation' }).then((s) => { if (alive) setPerm(s.state); }).catch(() => { /* not supported: rely on GPS errors */ });
    return () => { alive = false; };
  }, [loc.status]);
  const issue = where ? null
    : perm === 'denied' ? 'gps.blocked'
    : loc.status === 'OFF_COVERAGE' ? 'details.offCoverageBody'
    : loc.status === 'UNAVAILABLE' ? 'gps.unavailable'
    : loc.status === 'DENIED' ? 'gps.denied'
    : null;
  const exact = loc.coords ? t('location.coords', { lat: loc.coords.lat.toFixed(5), lon: loc.coords.lon.toFixed(5) }) : null;
  const near = loc.coords && places.length ? nearestPlace(places, loc.coords.lat, loc.coords.lon) : null;
  const nearText = near ? t('location.near', { place: lang === 'ta' && near.place.ta ? near.place.ta : near.place.name, d: formatDistance(near.distance_m) }) : null;
  const lineText = where ?? nearText ?? exact ?? (loc.status === 'OFF_COVERAGE' ? t('details.offCoverage')
    : loc.status === 'UNAVAILABLE' ? t('details.noSignal')
    : manual ? t('details.manual') : t('details.locating'));
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    if (where || manual || issue) { setSlow(false); return; }
    const id = setTimeout(() => setSlow(true), 10_000);
    return () => clearTimeout(id);
  }, [where, manual, issue]);
  return (
    <Shell screen="DETAILS" hideLang footer={<PillButton variant="ink" data-testid="details-continue" onClick={onContinue}>{t('details.continue')} →</PillButton>}>
      <button type="button" className="gh-icon-button" aria-label={t('details.back')} data-testid="back" onClick={onBack} style={{ alignSelf: 'flex-start' }}><IconBack /></button>
      <h1 data-testid="details-title" style={{ fontSize: 34, lineHeight: 1.05, letterSpacing: '-0.02em' }}>{t('details.title')}</h1>
      <p className="gh-muted">{t('details.sub')}</p>

      <section className="gh-card" aria-labelledby="contact-title" data-testid="contact-card">
        <h2 id="contact-title" className="gh-card__title">{t('details.contact')}</h2>
        <div role="radiogroup" aria-labelledby="contact-title" className="gh-radio-group">
          {CONTACTS.map((c) => (
            <RadioRow key={c} testId={`contact-${c}`} label={t(`details.contact.${c}`)} selected={contact === c} onSelect={() => onContact(c)} />
          ))}
        </div>
      </section>

      <section className="gh-card" aria-labelledby="loc-title" data-testid="location-card">
        <h2 id="loc-title" className="gh-card__title">{t('details.location')}</h2>
        <button type="button" className="gh-radio" data-testid="location-change" onClick={onChangeLocation} style={{ background: '#FFFFFF' }}>
          <span style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
            <IconPin size={20} />
            <span data-testid="location-line">{lineText}</span>
          </span>
          <IconChevron size={20} />
        </button>
        {loc.coords && (
          <p className="gh-small" data-testid="exact-position">
            {t('location.coords', { lat: loc.coords.lat.toFixed(5), lon: loc.coords.lon.toFixed(5) })}
            {loc.accuracy_m !== undefined && <> · {t('details.accuracy', { m: Math.round(loc.accuracy_m) })}</>}
          </p>
        )}
        {issue && (
          <>
            <Notice testId="details-issue">{t(issue)}</Notice>
            <BigButton variant="secondary" data-testid="details-enter-hand" onClick={onChangeLocation}>{t('details.manual')}</BigButton>
          </>
        )}
        {slow && !issue && (
          <>
            <Notice testId="details-slow">{t('details.slow')}</Notice>
            <BigButton variant="secondary" data-testid="details-enter-hand" onClick={onChangeLocation}>{t('details.manual')}</BigButton>
          </>
        )}
        <p className="gh-small">{t('details.original')}</p>
      </section>

      <section className="gh-card" aria-label={t('details.language')} data-testid="language-card" style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' }}>
        <span>
          <span style={{ fontWeight: 600, display: 'block' }}>{t('details.language')}</span>
          <span className="gh-small">{t('details.languageHint')}</span>
        </span>
        <LangSelect />
      </section>
    </Shell>
  );
}
