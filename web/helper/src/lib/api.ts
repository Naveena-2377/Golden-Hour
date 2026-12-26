// OWNER: M4. Thin typed client for the helper. The helper must work with NO server (VITE_API_BASE unset = serverless mode).
// VITE_API_BASE set, even to '' (same origin, e.g. through the Vite dev proxy), = server mode. An empty base is a valid
// same-origin server, so server mode is decided by whether the variable is defined, not by its value.
import type { MockAlertRequest, MockAlertResponse } from 'engine';

export const API_BASE: string = import.meta.env.VITE_API_BASE ?? '';
export const SERVER_MODE: boolean = import.meta.env.VITE_API_BASE !== undefined;
export const CORRIDOR_ID: string = import.meta.env.VITE_CORRIDOR_ID ?? 'corridor-x';
export const apiUrl = (path: string) => `${API_BASE}/v1${path}`;

/** Resolves null when there is no server or the call fails. Never throws, never blocks the flow. */
export async function postMockAlert(body: MockAlertRequest): Promise<MockAlertResponse | null> {
  if (!SERVER_MODE || !navigator.onLine) return null;
  try {
    const ctl = new AbortController(); const id = setTimeout(() => ctl.abort(), 5000);
    const r = await fetch(apiUrl('/alerts/mock'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal: ctl.signal });
    clearTimeout(id);
    return r.ok ? ((await r.json()) as MockAlertResponse) : null;
  } catch { return null; }
}
