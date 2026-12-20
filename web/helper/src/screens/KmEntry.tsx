// OWNER: M4. M4-04: pick a landmark + direction. Used when GPS is denied, slow or inaccurate (FR-05), or the person prefers it.
// The raw km marker is kept under "Advanced" for people who can read it off a road sign.
import { useState } from 'react';
import type { Dir, Pack, PackPoint } from 'engine';
import { BigButton } from '../components/BigButton';
import { Notice } from '../components/Banner';
import { Shell } from '../components/Shell';
import { useT } from '../i18n';
import { LANDMARKS, lookupKm, plainDirKey } from '../geo/kmLookup';

const GPS_HINT_KEY = { DENIED: 'gps.denied', INACCURATE: 'gps.inaccurate', UNAVAILABLE: 'gps.unavailable' } as const;

export function KmEntryScreen({ pack, hint, onSubmit, onBack, onRetryGps }: {
  pack: Pack; hint?: 'DENIED' | 'INACCURATE' | 'UNAVAILABLE'; onSubmit: (p: PackPoint) => void; onBack: () => void; onRetryGps?: () => void;
}) {
  const t = useT();
  const [landmark, setLandmark] = useState<number | null>(null);
  const [km, setKm] = useState('');
  const [dir, setDir] = useState<Dir | null>(null);
  const [err, setErr] = useState(false);
  const chosenKm = landmark ?? (km ? parseFloat(km) : NaN);
  const submit = () => {
    const p = dir ? lookupKm(pack, chosenKm, dir) : null;
    if (!p) { setErr(true); return; }
    onSubmit(p);
  };
  return (
    <Shell screen="KM_ENTRY" footer={<>
      <BigButton data-testid="km-submit" disabled={!dir || Number.isNaN(chosenKm)} onClick={submit}>{t('km.submit')}</BigButton>
      <BigButton variant="secondary" data-testid="back" onClick={onBack}>{t('common.back')}</BigButton>
    </>}>
      <h1>{t('km.pick.title')}</h1>
      {onRetryGps && <BigButton variant="secondary" data-testid="km-use-gps" onClick={onRetryGps}>{t('km.useGps')}</BigButton>}
      {hint && <Notice testId="gps-hint">{t(GPS_HINT_KEY[hint])}</Notice>}
      <p className="small">{t('km.pick.help')}</p>

      <fieldset className="stack" style={{ border: 0, padding: 0, margin: 0 }}>
        <legend><strong>{t('km.pick.landmark')}</strong></legend>
        {LANDMARKS.map((l) => (
          <BigButton key={l.km} variant="secondary" aria-pressed={landmark === l.km} data-testid={`landmark-${l.km}`}
            onClick={() => { setLandmark(l.km); setKm(''); setErr(false); }}>
            {t(l.key)}
          </BigButton>
        ))}
      </fieldset>

      <fieldset className="stack" style={{ border: 0, padding: 0, margin: 0 }}>
        <legend><strong>{t('km.pick.dir')}</strong></legend>
        {(['F', 'R'] as Dir[]).map((d) => (
          <BigButton key={d} variant="secondary" aria-pressed={dir === d} data-testid={`dir-${d}`} onClick={() => { setDir(d); setErr(false); }}>
            {t(plainDirKey(d))}
          </BigButton>
        ))}
      </fieldset>

      <details className="small">
        <summary>{t('km.pick.advanced')}</summary>
        <label className="stack">
          <span><strong>{t('km.label')}</strong></span>
          <input className="field" data-testid="km-input" inputMode="decimal" autoComplete="off" value={km}
            onChange={(e) => { setKm(e.target.value.replace(',', '.')); setLandmark(null); setErr(false); }} aria-invalid={err} />
        </label>
      </details>
      {err && <p role="alert" data-testid="km-error" style={{ color: 'var(--gh-red)', fontWeight: 700 }}>{t('km.not_found')}</p>}
    </Shell>
  );
}
