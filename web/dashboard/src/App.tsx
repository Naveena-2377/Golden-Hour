// OWNER: M4 (shell) / M3 (adds Login, Cases, Admin, Cards entries to PAGES). Hash routing keeps it static-hostable.
import { useEffect, useState, type ComponentType } from 'react';
import { GapMapPage } from './pages/GapMapPage';

export const PAGES: { id: string; title: string; Component: ComponentType }[] = [
  { id: 'gaps', title: 'Gap Map', Component: GapMapPage },
  // M3: { id: 'cards', title: 'Cards', Component: CardsPage }, { id: 'cases', ... }, { id: 'admin', ... }, { id: 'login', ... }
];

export function App() {
  const read = () => window.location.hash.replace(/^#\/?/, '') || PAGES[0].id;
  const [id, setId] = useState(read);
  useEffect(() => { const f = () => setId(read()); window.addEventListener('hashchange', f); return () => window.removeEventListener('hashchange', f); }, []);
  const Page = (PAGES.find((p) => p.id === id) ?? PAGES[0]).Component;
  return (
    <div className="dash">
      <header className="dash__head">
        <strong>Golden Hour</strong>
        <nav aria-label="Pages">{PAGES.map((p) => <a key={p.id} href={`#/${p.id}`} aria-current={p.id === id ? 'page' : undefined}>{p.title}</a>)}</nav>
      </header>
      <Page />
    </div>
  );
}
