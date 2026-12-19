// OWNER: M4. M4-06 / FR-16: signs, count, time, location, suggested hospital. Shown to the ambulance crew. No names, no GPS in logs.
import { useState } from 'react';
import { triage, type ApiException, type Pack } from 'engine';
import { BigButton } from '../components/BigButton';
import { LocationBlock } from '../components/LocationBlock';
import { Shell } from '../components/Shell';
import { UrgencyBadge } from '../components/UrgencyBadge';
import { useLang, useT, dataLang } from '../i18n';
import { countKey, signKeys } from '../lib/handover';
import { buildResultView } from '../lib/resultView';
import type { State } from '../app/state';

export function HandoverScreen({ state, pack, exceptions, onBack }: { state: State; pack: Pack; exceptions: ApiException[]; onBack: () => void }) {
  const t = useT(); const lang = useLang();
  const [now] = useState(() => new Date());
  const tri = triage(state.answers); const point = state.loc.point;
  if (!tri.colour || !point) return null;
  const view = buildResultView({ pack, exceptions, point, colour: tri.colour, now });
  const signs = signKeys(tri.reasons);
  const hosp = view.legs[0];
  const time = now.toLocaleTimeString(lang === 'ta' ? 'ta-IN' : 'en-IN', { hour: '2-digit', minute: '2-digit' });
  return (
    <Shell screen="HANDOVER" footer={<BigButton variant="secondary" data-testid="back" onClick={onBack}>{t('common.back')}</BigButton>}>
      <h1>{t('handover.title')}</h1>
      <p className="small">{t('handover.show')}</p>
      <UrgencyBadge colour={tri.colour} />
      <dl className="dl" data-testid="handover-card">
        <dt>{t('handover.signs')}</dt>
        <dd data-testid="h-signs">{signs.length ? <ul>{signs.map((k) => <li key={k}>{t(k)}</li>)}</ul> : t('handover.none')}</dd>
        <dt>{t('handover.count')}</dt><dd data-testid="h-count">{t(countKey(state.answers.casualties))}</dd>
        <dt>{t('handover.time')}</dt><dd data-testid="h-time">{time}</dd>
        <dt>{t('handover.hospital')}</dt>
        <dd data-testid="h-hospital">{hosp ? <>{hosp.hospital.name[dataLang(lang)]} · {t('result.level', { n: hosp.hospital.level })}</> : t('result.none_title')}</dd>
      </dl>
      <LocationBlock pack={pack} point={point} coords={state.loc.coords} />
    </Shell>
  );
}
