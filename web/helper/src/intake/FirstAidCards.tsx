// First aid until the ambulance arrives: sourced English cards chosen by rules from the report.
import { useEffect, useMemo, useState } from 'react';
import type { Answers } from 'engine';
import { useT } from '../i18n';
import { API_BASE, SERVER_MODE } from '../lib/api';
import { firstAidCardIds } from './firstAid';

interface Card { card_id: string; title: string; passages: string[]; source: { name: string; section: string } }

export function FirstAidCards({ answers, facts }: { answers: Answers; facts: Record<string, string> }) {
  const t = useT();
  const ids = useMemo(() => firstAidCardIds(answers, facts), [answers, facts]);
  const [cards, setCards] = useState<Card[] | null>(null);
  const [state, setState] = useState<'loading' | 'ready' | 'unavailable'>('loading');
  const key = ids.join(',');
  useEffect(() => {
    let alive = true;
    if (!ids.length) { setCards([]); setState('ready'); return; }
    if (!SERVER_MODE) { setState('unavailable'); return; }
    Promise.all(ids.map(async (id) => {
      try {
        const r = await fetch(`${API_BASE}/v2/first-aid/cards/${id}`);
        const j = (await r.json()) as { state: string; card: Card | null };
        return j.state === 'selected' ? j.card : null;
      } catch { return null; }
    })).then((list) => {
      if (!alive) return;
      const ok = list.filter((c): c is Card => c !== null);
      setCards(ok); setState(ok.length ? 'ready' : 'unavailable');
    });
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  return (
    <section className="gh-card" aria-label={t('firstaid.title')} data-testid="first-aid">
      <h2 className="gh-card__title">{t('firstaid.title')}</h2>
      <p className="gh-small">{t('firstaid.english')}</p>
      {state === 'loading' && <p className="gh-small">{t('common.loading')}</p>}
      {state === 'unavailable' && ids.length > 0 && <p className="gh-small" data-testid="first-aid-unavailable">{t('firstaid.unavailable')}</p>}
      {state === 'ready' && ids.length === 0 && <p className="gh-small" data-testid="first-aid-none">{t('firstaid.none')}</p>}
      {(cards ?? []).map((c) => (
        <article key={c.card_id} data-testid={`first-aid-${c.card_id}`} style={{ marginTop: 8 }}>
          <strong>{c.title}</strong>
          <ol className="gh-small" style={{ paddingLeft: 18 }}>
            {c.passages.map((p, i) => <li key={i}>{p}</li>)}
          </ol>
          <p className="gh-small">{t('firstaid.source')}: {c.source.name}, {c.source.section}</p>
        </article>
      ))}
    </section>
  );
}
