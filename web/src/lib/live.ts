import { useSyncExternalStore } from "react";
import { setClockStart } from "./format";
import type { Disruption, Flight, HubLive, Kpis, TickerMsg } from "./types";

export type LiveState = {
  connected: boolean;
  ready: boolean; // first full snapshot received
  t: number; // simulation time at the last tick
  wall: number; // performance.now() when that tick arrived
  speed: number;
  paused: boolean;
  model: string;
  kpis: Kpis;
  hubs: Record<string, HubLive & { closed?: boolean }>;
  disruptions: Disruption[];
  closedLanes: Set<string>;
  delayedLanes: Set<string>;
  ticker: TickerMsg[];
};

const EMPTY_KPIS: Kpis = { created: 0, delivered: 0, in_transit: 0, in_hubs: 0, on_time_pct: 100, reroutes: 0, held: 0, avg_transit_h: 0 };

class Live {
  state: LiveState = {
    connected: false, ready: false, t: 0, wall: 0, speed: 2, paused: false, model: "loading", kpis: EMPTY_KPIS,
    hubs: {}, disruptions: [], closedLanes: new Set(), delayedLanes: new Set(), ticker: [],
  };
  /** Mutable on purpose: the canvas reads this every frame without going through React. */
  flights = new Map<string, Flight>();
  private listeners = new Set<() => void>();
  private ws: WebSocket | null = null;
  private retry = 0;
  private started = false;
  private lastRoutine = 0;

  subscribe = (fn: () => void) => { this.listeners.add(fn); return () => { this.listeners.delete(fn); }; };
  getSnapshot = () => this.state;
  private set(patch: Partial<LiveState>) { this.state = { ...this.state, ...patch }; this.listeners.forEach((l) => l()); }

  /** Simulation time right now, extrapolated between ticks so motion stays smooth. */
  simNow(): number {
    const s = this.state;
    if (s.paused || !s.ready) return s.t;
    return s.t + Math.min((performance.now() - s.wall) / 1000, 1.2) * s.speed;
  }

  start() {
    if (this.started) return;
    this.started = true;
    this.open();
  }

  private open() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    // Static hosts (e.g. Vercel) cannot proxy WebSocket upgrades, so a build can point straight at the API.
    const override = (import.meta as { env?: Record<string, string | undefined> }).env?.VITE_WS_URL;
    const ws = new WebSocket(override || `${proto}://${location.host}/ws/live`);
    this.ws = ws;
    ws.onopen = () => { this.retry = 0; this.set({ connected: true }); };
    ws.onmessage = (e) => this.onMessage(JSON.parse(e.data));
    ws.onclose = () => {
      this.set({ connected: false });
      const wait = Math.min(8000, 500 * 2 ** this.retry++);
      setTimeout(() => this.open(), wait);
    };
    ws.onerror = () => ws.close();
  }

  private hubsFrom(rows: any[]): LiveState["hubs"] {
    const out: LiveState["hubs"] = {};
    for (const r of rows) {
      if (Array.isArray(r)) out[r[0]] = { queue: r[1], util: r[2], mult: r[3], closed: r[3] === 0 };
      else out[r.code] = { queue: r.queue, util: r.util, mult: r.mult, closed: r.closed };
    }
    return out;
  }

  private onMessage(m: any) {
    if (m.type === "full") {
      if (m.clock_start) setClockStart(m.clock_start);
      this.flights.clear();
      for (const f of m.flights as Flight[]) this.flights.set(f.id, f);
      this.set({
        ready: true, t: m.t, wall: performance.now(), speed: m.speed, paused: m.paused, model: m.model,
        kpis: m.kpis, hubs: this.hubsFrom(m.hubs), disruptions: m.disruptions,
        closedLanes: new Set(m.closed_lanes), delayedLanes: new Set(m.delayed_lanes), ticker: [],
      });
    } else if (m.type === "tick") {
      for (const f of m.flights as Flight[]) this.flights.set(f.id, f);
      const seen = new Set(this.state.ticker.map((x) => `${x.t}|${x.text}`));
      const nowMs = performance.now();
      // Routine news (deliveries, sorts) is rate-limited so the ticker stays readable; trouble always gets through.
      const fresh = (m.ticker as TickerMsg[]).filter((x) => {
        if (seen.has(`${x.t}|${x.text}`)) return false;
        if (x.prio <= 1) return true;
        if (nowMs - this.lastRoutine < 1500) return false;
        this.lastRoutine = nowMs;
        return true;
      });
      this.set({
        t: m.t, wall: performance.now(), speed: m.speed, paused: m.paused, model: m.model, kpis: m.kpis,
        hubs: this.hubsFrom(m.hubs), disruptions: m.disruptions, closedLanes: new Set(m.closed_lanes),
        delayedLanes: new Set(m.delayed_lanes),
        ticker: fresh.length ? [...this.state.ticker, ...fresh].slice(-40) : this.state.ticker,
      });
    }
  }

  /** Local optimistic update after the user changes speed or pauses. */
  patchControl(c: { speed?: number; paused?: boolean }) {
    this.set({ t: this.simNow(), wall: performance.now(), ...c });
  }
}

export const live = new Live();
export const useLive = () => useSyncExternalStore(live.subscribe, live.getSnapshot);
