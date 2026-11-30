import { AnimatePresence, motion } from "framer-motion";
import { useState } from "react";
import { Chart } from "../components/Chart";
import { SplitFlap } from "../components/SplitFlap";
import { api, ApiError } from "../lib/api";
import { clockShort, duration, pct } from "../lib/format";
import type { Geometry } from "../lib/geo";
import { live, useLive } from "../lib/live";
import type { NetworkData } from "../lib/types";

type Props = { net: NetworkData; geo: Geometry; go: (hash: string) => void };

export function Tower({ net, geo, go }: Props) {
  const L = useLive();
  const [sel, setSel] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const k = L.kpis;
  const now = live.simNow();
  const hub = sel ? net.hubs.find((h) => h.code === sel) : null;
  const hl = sel ? L.hubs[sel] : undefined;

  const run = async (id: string) => {
    setBusy(id); setErr(null);
    try { await api.scenario(id); } catch (e) { setErr(e instanceof ApiError ? e.message : "Something went wrong."); }
    setBusy(null);
  };
  const clear = async (id: number) => {
    try { await api.clearDisruption(id); } catch (e) { setErr(e instanceof ApiError ? e.message : "Something went wrong."); }
  };

  const recent = L.ticker.slice(-3);

  return (
    <div className="tower">
      <Chart net={net} geo={geo} parcels onParcel={(id) => go(`#/track/${id}`)} selectedHub={sel} onHub={(c) => setSel((s) => (s === c ? null : c))} />

      <section className="ov ov-tl tag" aria-label="Network right now">
        <h2>Network right now</h2>
        <div className="kpis">
          <SplitFlap label="Parcels in transit" value={k.in_transit} width={4} />
          <SplitFlap label="On time" value={k.on_time_pct >= 99.95 ? "100%" : `${k.on_time_pct.toFixed(1)}%`} width={5} />
        </div>
        <div className="kpis" style={{ marginBottom: 6 }}>
          <div className="sm"><SplitFlap label="Delivered" value={k.delivered} width={5} /></div>
          <div className="sm"><SplitFlap label="Re-routed" value={k.reroutes} width={4} /></div>
        </div>
        <div className={`hazard${L.disruptions.length ? " red" : ""}`} />
        <div className="small" style={{ marginTop: 6 }}>
          {L.ready ? <>Average door-to-door so far: <b>{duration(k.avg_transit_h || 0)}</b>. {k.in_hubs} parcels are inside hubs.</> : "Connecting to the network..."}
        </div>
      </section>

      <section className="ov ov-tr tag" aria-label="Legend" style={{ padding: "10px 16px 10px 14px" }}>
        <div className="legend">
          <div><span className="sw-sq" style={{ background: "var(--orange)" }} />Express parcel</div>
          <div><span className="sw-sq" style={{ background: "var(--kraft)" }} />Economy parcel</div>
          <div><span className="sw-sq" style={{ background: "var(--green)" }} />Sea freight</div>
          <div><span className="sw-sq" style={{ background: "var(--red)" }} />Re-routed</div>
          <div><span className="sw-ln" />Road <span className="sw-ln air" />Air <span className="sw-ln sea" />Sea</div>
        </div>
      </section>

      <section className={`ov ov-bl tag${L.disruptions.length ? " alert" : ""}`} aria-label="Disruptions">
        <h3>{L.disruptions.length ? "Trouble on the network" : "Test the network"}</h3>
        <AnimatePresence initial={false}>
          {L.disruptions.map((d) => (
            <motion.div key={d.id} className="dis" initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: "auto" }} exit={{ opacity: 0, height: 0 }}>
              <div>{d.label}<small>clears {clockShort(d.end_t)}, in {duration(Math.max(0, d.end_t - now))}</small></div>
              <button className="btn ghost sm" onClick={() => clear(d.id)} aria-label={`Clear ${d.label}`}>Clear</button>
            </motion.div>
          ))}
        </AnimatePresence>
        <div className="scn" style={{ marginTop: L.disruptions.length ? 10 : 0 }}>
          {net.scenarios.map((s) => (
            <button key={s.id} className="btn ghost sm" disabled={busy === s.id} onClick={() => run(s.id)}>
              {s.title} <span style={{ opacity: 0.6, fontWeight: 600 }}>for {duration(s.duration_h)}</span>
            </button>
          ))}
        </div>
        {err && <div className="err" role="alert">{err}</div>}
      </section>

      <AnimatePresence>
        {hub && (
          <motion.section key={hub.code} className="ov ov-br tag" aria-label={`${hub.name} hub`} initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 12 }} transition={{ duration: 0.18 }}>
            <h3>{hub.name} <span className="small">{hub.code}, {hub.country}</span></h3>
            <div className="small">{hub.tier === "gateway" ? "Gateway hub" : "Regional hub"}. Sorts {hub.sort_rate} parcels an hour.</div>
            {hl && (
              <>
                <div className={`meter${hl.util > 0.88 ? " hot" : ""}`}><i style={{ width: pct(hl.util) }} /></div>
                <div className="small" style={{ marginBottom: 8 }}>
                  {pct(hl.util)} busy over the last 6 hours, {hl.queue} parcels waiting
                  {hl.closed ? ". Closed right now." : hl.mult < 1 ? `. Running at ${pct(hl.mult)} of normal.` : "."}
                </div>
              </>
            )}
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <button className="btn sm" onClick={() => go(`#/route?from=${hub.code}`)}>Plan a route from here</button>
              <button className="btn ghost sm" onClick={() => setSel(null)}>Close</button>
            </div>
          </motion.section>
        )}
      </AnimatePresence>

      <div className="ticker" role="log" aria-live="off" aria-label="Network events">
        {recent.length === 0 && <span className="idle">{L.connected ? "Quiet on the network. Click a parcel to track it, or start a scenario." : "Waiting for the server..."}</span>}
        {recent.map((m, i) => (
          <span
            key={`${m.t}|${m.text}`}
            className={`item in${m.prio <= 1 && m.kind !== "DELIVERED" ? " bad" : ""}${m.prio === 0 ? " world" : ""}`}
            style={{ opacity: i === recent.length - 1 ? 1 : 0.55 }}
          >
            <b>{clockShort(m.t)}</b> {m.text}
          </span>
        ))}
      </div>
    </div>
  );
}
