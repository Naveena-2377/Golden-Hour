// OWNER: M4. Placeholder that proves the engine + bundled pack are wired. Replace with the real state machine (M4-02).
import { createRoot } from 'react-dom/client';
import { triage } from 'engine';
import pack from '../public/packs/corridor-x.json';

function App() {
  const r = triage({ casualties: 'two' });
  return (
    <main style={{ padding: 16, fontFamily: 'system-ui' }}>
      <p><strong>DEMO: not for real emergencies</strong></p>
      <h1>Golden Hour</h1>
      <p>Engine wired: triage(two hurt) = {r.colour}. Pack {pack.version} has {pack.points.length} points.</p>
      <p><a href="tel:108">Call 108</a> · <a href="tel:112">Call 112</a></p>
    </main>
  );
}
createRoot(document.getElementById('root')!).render(<App />);
