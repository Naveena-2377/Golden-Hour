// OWNER: M4. Thin typed client for the helper. The helper must work with NO server (VITE_API_BASE unset = serverless mode).
import type { MockAlertRequest, MockAlertResponse } from 'engine';

export const API_BASE: string = import.meta.env.VITE_API_BASE ?? '';
export const CORRIDOR_ID: string = import.meta.env.VITE_CORRIDOR_ID ?? 'corridor-x';
export const apiUrl = (path: string) => `${API_BASE}/v1${path}`;

/** Resolves null when there is no server or the call fails. Never throws, never blocks the flow. */
export async function postMockAlert(body: MockAlertRequest): Promise<MockAlertResponse | null> {
  if (!API_BASE || !navigator.onLine) return null;
  try {
    const ctl = new AbortController(); const id = setTimeout(() => ctl.abort(), 5000);
    const r = await fetch(apiUrl('/alerts/mock'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal: ctl.signal });
    clearTimeout(id);
    return r.ok ? ((await r.json()) as MockAlertResponse) : null;
  } catch { return null; }
}
