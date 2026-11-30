import { useEffect, useMemo, useRef, useState } from "react";
import { Barcode } from "../components/Barcode";
import { Chart } from "../components/Chart";
import { Gauge } from "../components/Gauge";
import { HubSelect } from "../components/HubSelect";
import { api, ApiError } from "../lib/api";
import { clockLong, duration, kg, pct, usd } from "../lib/format";
import { toPath, type Geometry } from "../lib/geo";
import type { NetworkData, ShipmentRow, ShipmentView, TimelineEvent } from "../lib/types";

type Props = { net: NetworkData; geo: Geometry; id: string | null; go: (hash: string) => void };

const SERVICE = { EXPRESS: "Express", ECONOMY: "Economy", FREIGHT: "Sea freight" } as const;

function statusText(v: ShipmentView, name: (c: string) => string): string {
  switch (v.status) {
    case "queued": return `Arrived at ${name(v.location!)}, in the sorting queue`;
    case "waiting": return `Sorted at ${name(v.location!)}, waiting for its departure`;
    case "in_flight": { const f = v.flown[v.flown.length - 1]; return f ? `Flying ${name(f.a)} to ${name(f.b)}` : "In flight"; }
    case "stuck": return `Held at ${name(v.location!)}, no route is open`;
    default: return `Delivered at ${name(v.dest)}`;
  }
}

function eventText(e: TimelineEvent, name: (c: string) => string): string {
  const d = e.data, at = e.hub ? name(e.hub) : "";
  switch (e.kind) {
    case "CREATED": return `Accepted at ${at}. Planned route: ${(d.plan as string[]).map(name).join(", ")}`;
    case "ARRIVED_HUB": return `Arrived at ${at}`;
    case "SORTED": return `Sorted at ${at} after ${duration(d.wait_h)} in the queue`;
    case "HELD": return `Departure from ${at} was full. Moved to ${clockLong(d.next_dep)}`;
    case "DEPARTED": return `Left ${at} for ${name(d.to)} by ${d.mode}. Due ${clockLong(d.arr_t)}`;
    case "REROUTED": return `Re-routed at ${at}: ${d.reason === "blocked" ? "the planned route was closed" : "a faster route opened"}. New route: ${(d.new as string[]).map(name).join(", ")}`;
    case "STUCK": return `Held at ${at}. No route is open right now`;
    case "RESUMED": return `Moving again from ${at}`;
    case "DELIVERED": return `Delivered at ${at}${d.late ? ", late" : ", on time"}`;
    default: return e.kind;
  }
}

export function Tracker({ net, geo, id, go }: Props) {
  const name = useMemo(() => { const m = new Map(net.hubs.map((h) => [h.code, h.name])); return (c: string) => m.get(c) ?? c; }, [net]);
  const [text, setText] = useState(id ?? "");
  const [view, setView] = useState<ShipmentView | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [lists, setLists] = useState<Record<string, ShipmentRow[]>>({});
  const [from, setFrom] = useState("IDR");
  const [to, setTo] = useState("SIN");
  const [svc, setSvc] = useState("EXPRESS");
  const [busy, setBusy] = useState(false);
  const seen = useRef(0);

  useEffect(() => { setText(id ?? ""); setView(null); setErr(null); seen.current = 0; }, [id]);

  // Load, then keep fresh while the parcel is still moving.
  useEffect(() => {
    if (!id) return;
    let stop = false, timer: number;
    const tick = async () => {
      try {
        const v = await api.shipment(id);
        if (stop) return;
        setView(v); setErr(null);
        if (v.status !== "delivered") timer = window.setTimeout(tick, 1500);
      } catch (e) {
        if (stop) return;
        setErr(e instanceof ApiError ? e.message : "Something went wrong.");
        if (!(e instanceof ApiError && e.status === 404)) timer = window.setTimeout(tick, 4000);
      }
    };
    void tick();
    return () => { stop = true; window.clearTimeout(timer); };
  }, [id]);

  // Suggestions when nothing is selected.
  useEffect(() => {
    if (id) return;
    let stop = false, timer: number;
    const load = async () => {
      try {
        const [a, b, c] = await Promise.all([api.shipments("rerouted", 5), api.shipments("stuck", 5), api.shipments("active", 5)]);
        if (!stop) setLists({ "Re-routed": a, "Held with no route": b, "In the network now": c });
      } catch { /* the Tower shows connection problems; here we just stay empty */ }
      if (!stop) timer = window.setTimeout(load, 5000);
    };
    void load();
    return () => { stop = true; window.clearTimeout(timer); };
  }, [id]);

  const submit = (e: React.FormEvent) => { e.preventDefault(); const t = text.trim().toUpperCase(); if (t) go(`#/track/${t}`); };
  const send = async () => {
    setBusy(true); setErr(null);
    try { const v = await api.createShipment({ origin: from, dest: to, service: svc, weight_kg: 5 }); go(`#/track/${v.id}`); }
    catch (e) { setErr(e instanceof ApiError ? e.message : "Something went wrong."); }
    setBusy(false);
  };

  const v = view;
  const events = v ? [...v.timeline].reverse() : [];
  const fresh = events.length - seen.current;
  useEffect(() => { if (v) seen.current = v.timeline.length; });

  const stamps: { t: string; ok?: boolean }[] = [];
  if (v) {
    if (v.status === "delivered") stamps.push(v.on_time ? { t: "On time", ok: true } : { t: "Late" });
    if (v.reroutes) stamps.push({ t: `Re-routed ${v.reroutes > 1 ? `x${v.reroutes}` : ""}`.trim() });
    if (v.status === "stuck") stamps.push({ t: "Held" });
  }

  const flownPaths = v ? v.flown.map((f) => toPath(geo.lane(f.a, f.b))) : [];
  const origPaths = v ? v.plan_original.slice(1).map((c, i) => toPath(geo.lane(v.plan_original[i], c))) : [];
  const nextNodes = v ? v.plan.slice(v.flown.length) : [];
  const nextPaths = nextNodes.slice(1).map((c, i) => toPath(geo.lane(nextNodes[i], c)));
  const mark = v && v.location ? geo.xy.get(v.location) : null;

  return (
    <div className="track">
      <div className="track-side">
        <form className="tag" onSubmit={submit}>
          <h2>Track a parcel</h2>
          <label className="sr" htmlFor="wb">Waybill number</label>
          <div className="search">
            <input id="wb" value={text} onChange={(e) => setText(e.target.value)} placeholder="LH440000123" autoComplete="off" spellCheck={false} />
            <button className="btn" type="submit">Track</button>
          </div>
          {err && <div className="err" role="alert">{err}</div>}
        </form>

        {!id && (
          <>
            {Object.entries(lists).map(([title, rows]) => rows.length > 0 && (
              <div key={title}>
                <div className="small" style={{ marginBottom: 4 }}>{title}</div>
                <div className="picks">{rows.map((r) => <button key={r.id} className="pick" onClick={() => go(`#/track/${r.id}`)} title={`${name(r.origin)} to ${name(r.dest)}`}>{r.id} {r.origin}-{r.dest}</button>)}</div>
              </div>
            ))}
            <div className="tag">
              <h3>Send a test parcel</h3>
              <div className="row2">
                <HubSelect id="tf" label="From" value={from} onChange={setFrom} hubs={net.hubs} />
                <HubSelect id="tt" label="To" value={to} onChange={setTo} hubs={net.hubs} />
              </div>
              <label className="field"><span>Service</span>
                <select value={svc} onChange={(e) => setSvc(e.target.value)}>
                  <option value="EXPRESS">Express: fastest route</option>
                  <option value="ECONOMY">Economy: balance of time and cost</option>
                  <option value="FREIGHT">Sea freight: cheapest and greenest</option>
                </select>
              </label>
              <button className="btn" onClick={send} disabled={busy || from === to}>{from === to ? "Pick two different hubs" : busy ? "Sending..." : "Send parcel"}</button>
            </div>
          </>
        )}

        {v && (
          <article className="waybill" aria-label={`Waybill ${v.id}`}>
            <div className="stamps">
              {stamps.map((s, i) => <span key={s.t} className={`stamp stamp-in${s.ok ? " ok" : ""}`} style={{ ["--d" as string]: `${0.2 + i * 0.25}s` }}>{s.t}</span>)}
            </div>
            <h2>Waybill {v.id}</h2>
            <div className="sub">{name(v.origin)} to {name(v.dest)}</div>
            <div className="row"><span>Service</span><span>{SERVICE[v.service]}</span></div>
            <div className="row"><span>Weight</span><span>{kg(v.weight_kg)}</span></div>
            <div className="row"><span>Status</span><span>{statusText(v, name)}</span></div>
            <div className="row"><span>Accepted</span><span>{clockLong(v.created_t)}</span></div>
            <div className="row"><span>Deadline</span><span>{clockLong(v.deadline_t)}</span></div>
            {v.delivered_t != null && <div className="row"><span>Delivered</span><span>{clockLong(v.delivered_t)}, {Math.abs(v.deadline_t - v.delivered_t) < 0.05 ? "right on the deadline" : v.on_time ? `${duration(v.deadline_t - v.delivered_t)} early` : `${duration(v.delivered_t - v.deadline_t)} late`}</span></div>}
            <div className="row"><span>Planned</span><span>{duration(v.planned_transit_h)}{v.planned_cost != null ? `, ${usd(v.planned_cost)}, ${kg(v.planned_co2 ?? 0)} CO2` : ""}</span></div>
            {v.risk ? (
              <div style={{ marginTop: 10 }}>
                <div className="row" style={{ borderBottom: 0 }}><span>Chance of arriving late</span><span style={{ fontSize: 20 }}>{pct(v.risk.p, v.risk.p < 0.1 ? 1 : 0)}</span></div>
                <Gauge p={v.risk.p} />
                <div className="risk-line">
                  {v.risk.explain.length === 0 && <span>Nothing on the route stands out.</span>}
                  {v.risk.explain.map((f) => <span key={f.feature}>{f.effect > 0 ? <b>Raises the risk:</b> : <span className="good">Lowers the risk:</span>} {f.text}</span>)}
                </div>
              </div>
            ) : v.status !== "delivered" ? (
              <div className="risk-line" style={{ marginTop: 10 }}>Late-risk model is warming up. It trains once, then stays ready.</div>
            ) : null}
            <Barcode code={v.id} />
          </article>
        )}
      </div>

      <div className="track-main">
        <div className="track-map">
          <Chart net={net} geo={geo} parcels only={v?.id} focusId={v?.id} dim={!!v} onParcel={(pid) => go(`#/track/${pid}`)} labelHubs={new Set(v ? [...v.plan, ...v.plan_original] : [])}>
            {v && (
              <g>
                {origPaths.map((d, i) => <path key={`o${i}`} d={d} className="route other air" />)}
                {nextPaths.map((d, i) => <path key={`n${i}`} d={d} className="route under" opacity="0.65" />)}
                {flownPaths.map((d, i) => <path key={`f${i}`} d={d} className="route main" />)}
                {mark && <rect className="pulse-mark" x={mark[0] - 8} y={mark[1] - 8} width="16" height="16" fill="#F28C00" stroke="#0E2230" strokeWidth="2.5" />}
              </g>
            )}
          </Chart>
          {!v && !err && <div className="tag lab-note"><div className="small" style={{ color: "var(--ink)" }}>Every square on the map is a parcel. Click one to follow it.</div></div>}
        </div>
        <div className="timeline" aria-label="Parcel history">
          {!v && <div className="empty">Enter a waybill number, pick a parcel from the list, or click one on the map.</div>}
          {v && <ol>
            {events.map((e, i) => (
              <li key={`${e.kind}-${e.t}-${i}`} className={`ev ${e.kind}${i < Math.max(fresh, v.timeline.length > 12 ? 3 : 20) && i < 20 ? " stamp-in" : ""}`} style={{ ["--d" as string]: `${Math.min(i, 8) * 0.06}s` }}>
                <time>{clockLong(e.t)}</time><i /><span>{eventText(e, name)}</span>
              </li>
            ))}
          </ol>}
        </div>
      </div>
    </div>
  );
}
