// OWNER: M4. Event hook. The queue (store/eventQueue.ts) installs the sink. Payloads must never carry lat/lon/name/phone.
type Sink = (type: string, payload: Record<string, unknown>) => void;
let sink: Sink = () => {};
export function setTrackSink(s: Sink) { sink = s; }
export function track(type: string, payload: Record<string, unknown> = {}) { try { sink(type, payload); } catch { /* logging must never break the flow */ } }
