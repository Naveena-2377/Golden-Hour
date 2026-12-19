// Profile tab: language and the honest status of this build.
import { LangSelect } from '../components/LangSelect';
import { Shell } from '../components/Shell';
import { useT } from '../i18n';
import type { Pack } from 'engine';

export function ProfileScreen({ pack }: { pack: Pack }) {
  const t = useT();
  return (
    <Shell screen="PROFILE">
      <h1 data-testid="profile-title">{t('profile.title')}</h1>
      <section className="gh-card" style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' }}>
        <span style={{ fontWeight: 600 }}>{t('lang.label')}</span>
        <LangSelect />
      </section>
      <section className="gh-card" aria-label={t('profile.title')}>
        <p>{t('profile.build')}</p>
        <p className="gh-small">{t('profile.pack', { version: pack.version, rules: pack.rules_version })}</p>
        <p className="gh-small">{t('profile.rules')}</p>
        <p className="gh-small">{t('profile.demo')}</p>
      </section>
    </Shell>
  );
}
