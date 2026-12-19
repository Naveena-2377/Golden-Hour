// OWNER: M4. M4-04: highway kilometre + direction. Used when GPS is denied, slow or inaccurate (FR-05), or the person prefers it.
import { useState } from 'react';
import type { Dir, Pack, PackPoint } from 'engine';
import { BigButton } from '../components/BigButton';
import { Notice } from '../components/Banner';
import { Shell } from '../components/Shell';
import { useLang, useT, dataLang } from '../i18n';
import { lookupKm } from '../geo/kmLookup';

export function KmEntryScreen({ pack, hint, onSubmit, onBack }: {
  pack: Pack; hint?: 'DENIED' | 'INACCURATE'; onSubmit: (p: PackPoint) => void; onBack: () => void;
}) {
  const t = useT(); const lang = useLang();
  const [km, setKm] = useState(''); const [dir, setDir] = useState<Dir | null>(null); const [err, setErr] = useState(false);
  const submit = () => {
    const p = dir ? lookupKm(pack, parseFloat(km), dir) : null;
    if (!p) { setErr(true); return; }
    onSubmit(p);
  };
  return (
    <Shell screen="KM_ENTRY" footer={<>
      <BigButton data-testid="km-submit" disabled={!km || !dir} onClick={submit}>{t('km.submit')}</BigButton>
      <BigButton variant="secondary" data-testid="back" onClick={onBack}>{t('common.back')}</BigButton>
    </>}>
      <h1>{t('km.title')}</h1>
      {hint && <Notice testId="gps-hint">{t(hint === 'DENIED' ? 'gps.denied' : 'gps.inaccurate')}</Notice>}
      <p className="small">{t('km.help')} · {pack.corridor.highway}</p>
      <label className="stack">
        <span><strong>{t('km.label')}</strong></span>
        <input className="field" data-testid="km-input" inputMode="decimal" autoComplete="off" value={km}
          onChange={(e) => { setKm(e.target.value.replace(',', '.')); setErr(false); }} aria-invalid={err} />
      </label>
      <fieldset className="stack" style={{ border: 0, padding: 0, margin: 0 }}>
        <legend><strong>{t('km.dir')}</strong></legend>
        {(['F', 'R'] as Dir[]).map((d) => (
          <BigButton key={d} variant="secondary" aria-pressed={dir === d} data-testid={`dir-${d}`} onClick={() => { setDir(d); setErr(false); }}>
            {pack.corridor.dir_labels[d][dataLang(lang)]}
          </BigButton>
        ))}
      </fieldset>
      {err && <p role="alert" data-testid="km-error" style={{ color: 'var(--gh-red)', fontWeight: 700 }}>{t('km.not_found')}</p>}
    </Shell>
  );
}
