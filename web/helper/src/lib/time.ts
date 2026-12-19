// OWNER: M4. Small pure helpers.
export function daysSince(iso: string, now: Date): number {
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00Z` : iso).getTime();
  return Math.max(0, Math.floor((now.getTime() - d) / 86_400_000));
}
export const minutesFromSeconds = (s: number) => Math.max(1, Math.round(s / 60));
export const kmFromMetres = (m: number) => (m / 1000).toFixed(1);
/** Local clock time for records (advice, arrival). Tamil uses the Tamil locale digits. */
export function formatTime(ts: number, lang: 'en' | 'ta' | 'tg'): string {
  return new Date(ts).toLocaleTimeString(lang === 'ta' ? 'ta-IN' : 'en-IN', { hour: '2-digit', minute: '2-digit' });
}
