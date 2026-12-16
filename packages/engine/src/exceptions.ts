// OWNER: M2. docs/02_ARCHITECTURE.md section 9.2
import type { ApiException, Capability, Cand } from './types';

export function splitByException(
  cands: Cand[], required: Capability[], exceptions: ApiException[], now: string,
) {
  const ok: Cand[] = [];
  const skipped: { hospital_id: string; capability: Capability; until_ts: string }[] = [];
  for (const c of cands) {
    const hit = exceptions.find(
      (e) => e.hospital_id === c[0] && required.includes(e.capability) && e.from_ts <= now && now < e.until_ts,
    );
    if (hit) skipped.push({ hospital_id: c[0], capability: hit.capability, until_ts: hit.until_ts });
    else ok.push(c);
  }
  return { ok, skipped };
}
