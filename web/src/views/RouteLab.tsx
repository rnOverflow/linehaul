import { motion } from "framer-motion";
import { useEffect, useMemo, useState } from "react";
import { Chart } from "../components/Chart";
import { HubSelect } from "../components/HubSelect";
import { Tradeoff } from "../components/Tradeoff";
import { api, ApiError } from "../lib/api";
import { clockShort, duration, kg, usd } from "../lib/format";
import { toPath, type Geometry } from "../lib/geo";
import { useLive } from "../lib/live";
import type { NetworkData, RouteOption, RouteResponse } from "../lib/types";

type Props = { net: NetworkData; geo: Geometry; query: URLSearchParams };

function mix(o: RouteOption) {
  const total = o.legs.reduce((s, l) => s + l.km, 0) || 1;
  const by: Record<string, number> = { air: 0, road: 0, sea: 0 };
  for (const l of o.legs) by[l.mode] += l.km;
  return Object.entries(by).filter(([, v]) => v > 0).map(([m, v]) => ({ m, w: (v / total) * 100, km: v }));
}

export function RouteLab({ net, geo, query }: Props) {
  const L = useLive();
  const [origin, setOrigin] = useState(query.get("from") || "IDR");
  const [dest, setDest] = useState(query.get("to") || "CVG");
  const [weight, setWeight] = useState("10");
  const [deadline, setDeadline] = useState("");
  const [res, setRes] = useState<RouteResponse | null>(null);
  const [sel, setSel] = useState(0);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [run, setRun] = useState(0);

  const find = async () => {
    setLoading(true); setErr(null);
    try {
      const body: { origin: string; dest: string; weight_kg: number; deadline_h?: number } = { origin, dest, weight_kg: Number(weight) || 5 };
      if (deadline.trim()) body.deadline_h = Number(deadline);
      const r = await api.route(body);
      setRes(r); setSel(0); setRun((n) => n + 1);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Something went wrong."); setRes(null);
    }
    setLoading(false);
  };
  useEffect(() => { void find(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, []);

  const names = useMemo(() => new Map(net.hubs.map((h) => [h.code, h.name])), [net]);
  const opts = res?.options ?? [];
  const cur = opts[sel];
  const labelHubs = useMemo(() => new Set(cur ? cur.nodes : []), [cur]);
  const legPaths = (o: RouteOption) => o.legs.map((l) => ({ l, d: toPath(geo.lane(l.a, l.b)) }));

  return (
    <div className="lab">
      <div className="lab-side">
        <form className="tag" onSubmit={(e) => { e.preventDefault(); void find(); }}>
          <h2>Find a route</h2>
          <div className="row2">
            <HubSelect id="from" label="From" value={origin} onChange={setOrigin} hubs={net.hubs} />
            <HubSelect id="to" label="To" value={dest} onChange={setDest} hubs={net.hubs} />
          </div>
          <div className="row2">
            <label className="field"><span>Weight (kg)</span><input inputMode="decimal" value={weight} onChange={(e) => setWeight(e.target.value)} /></label>
            <label className="field"><span>Deadline in hours (optional)</span><input inputMode="numeric" placeholder="none" value={deadline} onChange={(e) => setDeadline(e.target.value)} /></label>
          </div>
          <button className="btn" type="submit" disabled={loading}>{loading ? "Searching..." : "Find routes"}</button>
          {err && <div className="err" role="alert">{err}</div>}
        </form>

        {opts.length > 0 && (
          <>
            <div className="small" style={{ padding: "0 2px" }}>
              {opts.length} routes that nothing else beats on time, cost and CO2 together. Leaving {clockShort(res!.t0)}, under today's conditions.
            </div>
            <Tradeoff options={opts} selected={sel} onSelect={setSel} />
            <div className="opts" role="list">
              {opts.map((o, i) => {
                const miss = !o.meets_deadline;
                return (
                  <motion.button
                    layout key={`${run}-${o.nodes.join()}`} role="listitem" className="opt" aria-pressed={i === sel} onClick={() => setSel(i)}
                    initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: i * 0.07, duration: 0.25 }}
                  >
                    <div className="names">
                      {o.labels.map((l) => <span key={l} className={`chip ${l}`}>{l[0].toUpperCase() + l.slice(1)}</span>)}
                      {miss && <span className="chip late">Misses deadline</span>}
                    </div>
                    <div className="nums">
                      <div>{duration(o.transit_h)}<small>door to door</small></div>
                      <div>{usd(o.cost)}<small>for {kg(res!.weight_kg)}</small></div>
                      <div>{kg(o.co2)}<small>CO2</small></div>
                    </div>
                    <div className="mix" aria-hidden="true">{mix(o).map((p) => <i key={p.m} className={p.m} style={{ width: `${p.w}%` }} />)}</div>
                    <div className="hops">{o.nodes.map((c) => names.get(c) ?? c).join(", ")}</div>
                  </motion.button>
                );
              })}
            </div>
            <div className="legend" style={{ padding: "0 2px" }}>
              <div><span className="sw-sq" style={{ background: "var(--ink)" }} />By air <span className="sw-sq" style={{ background: "var(--kraft)" }} />By road <span className="sw-sq" style={{ background: "var(--green)" }} />By sea</div>
            </div>
          </>
        )}
        {!loading && res && opts.length === 0 && <div className="empty">No route is open between those hubs right now. Clear a disruption in the Tower and try again.</div>}
      </div>

      <div className="lab-map">
        <Chart net={net} geo={geo} dim={!!cur} labelHubs={labelHubs}>
          {opts.map((o, i) => i !== sel && (
            <g key={`o-${run}-${i}`}>{legPaths(o).map(({ l, d }, j) => <path key={j} d={d} className="route other" />)}</g>
          ))}
          {cur && (
            <g key={`s-${run}-${sel}`}>
              {legPaths(cur).map(({ l, d }, j) => <path key={`u${j}`} d={d} pathLength={1} className="route under draw" style={{ ["--d" as string]: `${j * 0.22}s` }} />)}
              {legPaths(cur).map(({ l, d }, j) => <path key={`m${j}`} d={d} className={`route main fade ${l.mode === "road" ? "" : l.mode}`} style={{ ["--d" as string]: `${j * 0.22}s` }} />)}
            </g>
          )}
        </Chart>
        {L.disruptions.length > 0 && (
          <div className="tag alert lab-note"><div className="small" style={{ color: "var(--red)" }}>Routes below avoid {L.disruptions.map((d) => d.label).join("; ")}.</div></div>
        )}
      </div>
    </div>
  );
}
