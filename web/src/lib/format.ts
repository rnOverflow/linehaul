// Simulation time is "hours since the clock started". The server tells us the start instant (a Monday).
let clockStart = Date.parse("2027-01-04T00:00:00Z");
export const setClockStart = (iso: string) => { const v = Date.parse(iso); if (!Number.isNaN(v)) clockStart = v; };

const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const p2 = (n: number) => String(n).padStart(2, "0");

export function simDate(t: number): Date { return new Date(clockStart + t * 3_600_000); }
/** "Mon 14:20" */
export function clockShort(t: number): string { const d = simDate(t); return `${DAYS[d.getUTCDay()]} ${p2(d.getUTCHours())}:${p2(d.getUTCMinutes())}`; }
/** "4 Jan, 14:20" */
export function clockLong(t: number): string { const d = simDate(t); return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}, ${p2(d.getUTCHours())}:${p2(d.getUTCMinutes())}`; }
/** "29 h", "2 d 5 h", "23 d" */
export function duration(h: number): string {
  if (h < 1) return `${Math.max(1, Math.round(h * 60))} min`;
  if (h < 48) return `${h < 10 ? h.toFixed(1).replace(/\.0$/, "") : Math.round(h)} h`;
  const d = Math.floor(h / 24), r = Math.round(h - d * 24);
  return r ? `${d} d ${r} h` : `${d} d`;
}
export const usd = (v: number) => `$${v < 100 ? v.toFixed(2) : Math.round(v).toLocaleString("en-US")}`;
export const kg = (v: number) => `${v < 10 ? v.toFixed(1) : Math.round(v)} kg`;
export const pct = (v: number, d = 0) => `${(v * 100).toFixed(d)}%`;
