// Emergency details (spec screen 2): contact status radio rows, accident location (incident location, kept apart from
// the moving location), preferred language, Continue. Contact status decides who the reporter is in the handover.
import type { Pack, PackPoint } from 'engine';
import { RadioRow } from '../components/RadioRow';
import { PillButton } from '../components/PillButton';
import { LangSelect } from '../components/LangSelect';
import { Shell } from '../components/Shell';
import { IconBack, IconChevron, IconPin } from '../components/Icons';
import { dataLang, useLang, useT } from '../i18n';
import type { ContactStatus } from '../app/workflow';
import type { Location } from '../app/state';

const CONTACTS: ContactStatus[] = ['with_patient', 'reporting_for_other', 'not_with_patient'];

export function DetailsScreen({ pack, loc, contact, onContact, onBack, onChangeLocation, onContinue }: {
  pack: Pack; loc: Location; contact: ContactStatus; onContact: (c: ContactStatus) => void;
  onBack: () => void; onChangeLocation: () => void; onContinue: () => void;
}) {
  const t = useT(); const lang = useLang();
  const point: PackPoint | undefined = loc.point;
  const where = point && (loc.status === 'FIXED' || loc.status === 'MANUAL')
    ? `${pack.corridor.highway} · ${t('location.km', { n: point.km })} · ${pack.corridor.dir_labels[point.dir][dataLang(lang)]}`
    : null;
  const manual = loc.status === 'DENIED' || loc.status === 'INACCURATE';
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
            <span data-testid="location-line">{where ?? (manual ? t('details.manual') : t('details.locating'))}</span>
          </span>
          <IconChevron size={20} />
        </button>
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
