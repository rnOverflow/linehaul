import { memo, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { H, W, Geometry, graticuleD, landD, pointAt, sphereD, toPath } from "../lib/geo";
import { live, useLive } from "../lib/live";
import { pct } from "../lib/format";
import type { Flight, NetworkData } from "../lib/types";

let booted = false; // play the load sequence once per page load, not on every tab change

// Label nudges where hubs sit close together (Europe, India)
const NUDGE: Record<string, [number, number]> = {
  EMA: [-30, -7], BRU: [-30, 5], MXP: [-2, 17], WAW: [8, -6], LEJ: [7, -9], IST: [8, 8], CAI: [8, 8],
  BOM: [-32, 7], DEL: [7, -8], HYD: [8, 11], BLR: [-31, 13], MAA: [8, 12], IDR: [9, -10], DXB: [8, 4], BAH: [-30, -3],
  KUL: [-30, 4], BKK: [8, -8], SIN: [8, 12], MIA: [8, 10], ORD: [-34, -5], JFK: [7, -8], YYZ: [-30, -9], CVG: [-34, 12],
};

export type Fit = { w: number; h: number; s: number; ox: number; oy: number };
function useFit(ref: React.RefObject<HTMLElement | null>): Fit {
  const [fit, setFit] = useState<Fit>({ w: 1, h: 1, s: 1, ox: 0, oy: 0 });
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => {
      const w = el.clientWidth, h = el.clientHeight, s = Math.min(w / W, h / H);
      setFit({ w, h, s, ox: (w - W * s) / 2, oy: (h - H * s) / 2 });
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [ref]);
  return fit;
}

const SVC_COLOR: Record<string, string> = { X: "#F28C00", E: "#C9A272", F: "#2E7D5B" };
const SVC_SIZE: Record<string, number> = { X: 7, E: 6, F: 8 };

type Props = {
  net: NetworkData;
  geo: Geometry;
  parcels?: boolean;
  onParcel?: (id: string) => void;
  focusId?: string;
  only?: string; // draw just this parcel (Tracker)
  labelHubs?: Set<string>;
  onHub?: (code: string) => void;
  selectedHub?: string | null;
  dim?: boolean;
  children?: ReactNode;
};

type Hover = { kind: "hub"; code: string; x: number; y: number } | { kind: "parcel"; id: string; x: number; y: number; text: string } | null;

function ChartInner({ net, geo, parcels, onParcel, focusId, only, labelHubs, onHub, selectedHub, dim, children }: Props) {
  const L = useLive();
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const pos = useRef<{ id: string; x: number; y: number; text: string }[]>([]);
  const fit = useFit(box);
  const fitRef = useRef(fit);
  fitRef.current = fit;
  const [hover, setHover] = useState<Hover>(null);
  const playBoot = useRef(!booted);
  useEffect(() => { booted = true; }, []);

  const lanes = useMemo(
    () => net.lanes.map((l) => ({ ...l, d: toPath(geo.lane(l.a, l.b)) })),
    [net, geo],
  );

  // ---- parcels on a canvas, driven by the live store every frame ----
  useEffect(() => {
    if (!parcels) return;
    const cv = canvas.current;
    if (!cv) return;
    const ctx = cv.getContext("2d");
    if (!ctx) return;
    let raf = 0;
    const draw = () => {
      raf = requestAnimationFrame(draw);
      if (document.hidden) return;
      const { w, h, s, ox, oy } = fitRef.current;
      const dpr = window.devicePixelRatio || 1;
      if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      ctx.setTransform(dpr * s, 0, 0, dpr * s, dpr * ox, dpr * oy);
      const t = live.simNow();
      const out: typeof pos.current = [];
      const flights = live.flights;
      for (const f of flights.values() as IterableIterator<Flight>) {
        if (f.arr < t - 0.02) { flights.delete(f.id); continue; }
        if (only && f.id !== only) continue;
        const span = f.arr - f.dep || 1;
        const u = Math.min(1, Math.max(0, (t - f.dep) / span));
        const poly = geo.lane(f.a, f.b);
        const [x, y] = pointAt(poly, u);
        const color = f.rr ? "#B8352A" : SVC_COLOR[f.svc];
        const sz = (only ? 11 : SVC_SIZE[f.svc]) / Math.max(0.7, Math.min(1.3, s)) * 0.85;
        const [tx, ty] = pointAt(poly, Math.max(0, u - 0.035));
        if (Math.hypot(x - tx, y - ty) < 60) {
          ctx.globalAlpha = 0.4; ctx.strokeStyle = color; ctx.lineWidth = 1.6 / s;
          ctx.beginPath(); ctx.moveTo(tx, ty); ctx.lineTo(x, y); ctx.stroke(); ctx.globalAlpha = 1;
        }
        ctx.fillStyle = color; ctx.strokeStyle = "#0E2230"; ctx.lineWidth = 1.2 / s;
        ctx.fillRect(x - sz / 2, y - sz / 2, sz, sz); ctx.strokeRect(x - sz / 2, y - sz / 2, sz, sz);
        out.push({ id: f.id, x, y, text: `${f.id}  ${f.a} to ${f.b}` });
        if (f.id === focusId) {
          ctx.strokeStyle = "#0E2230"; ctx.lineWidth = 2.2 / s; ctx.strokeRect(x - 9, y - 9, 18, 18);
        }
      }
      pos.current = out;
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [parcels, geo, focusId, only]);

  const toView = (e: React.PointerEvent | React.MouseEvent) => {
    const r = box.current!.getBoundingClientRect();
    const { s, ox, oy } = fitRef.current;
    return { px: e.clientX - r.left, py: e.clientY - r.top, vx: (e.clientX - r.left - ox) / s, vy: (e.clientY - r.top - oy) / s };
  };
  const nearest = (vx: number, vy: number, reach: number) => {
    let best: (typeof pos.current)[number] | null = null, bd = reach;
    for (const p of pos.current) { const d = Math.hypot(p.x - vx, p.y - vy); if (d < bd) { bd = d; best = p; } }
    return best;
  };
  const onMove = (e: React.PointerEvent) => {
    if (!parcels) return;
    const { px, py, vx, vy } = toView(e);
    const p = nearest(vx, vy, 8 / Math.max(fitRef.current.s, 0.5));
    setHover((h) => {
      if (p) return { kind: "parcel", id: p.id, x: px, y: py, text: p.text };
      return h && h.kind === "parcel" ? null : h;
    });
  };
  const onClick = (e: React.MouseEvent) => {
    if (!parcels || !onParcel) return;
    const { vx, vy } = toView(e);
    const p = nearest(vx, vy, 10 / Math.max(fitRef.current.s, 0.5));
    if (p) onParcel(p.id);
  };

  const dis = L.disruptions;
  const ringHubs = useMemo(() => {
    const m = new Map<string, number>();
    for (const d of dis) for (const h of d.hubs) m.set(h, Math.max(m.get(h) ?? 0, d.severity));
    return m;
  }, [dis]);

  const hoveredHub = hover?.kind === "hub" ? net.hubs.find((h) => h.code === hover.code) : null;
  const hl = hoveredHub ? L.hubs[hoveredHub.code] : undefined;

  return (
    <div
      ref={box}
      className={`chart${dim ? " dim" : ""}`}
      onPointerMove={onMove}
      onClick={onClick}
      style={{ cursor: hover?.kind === "parcel" ? "pointer" : undefined }}
    >
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="xMidYMid meet" role="img" aria-label="Map of the parcel network">
        <defs>
          <pattern id="hatch" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <line x1="0" y1="0" x2="0" y2="7" stroke="#B8352A" strokeWidth="2" />
          </pattern>
          <pattern id="stipple" width="6" height="6" patternUnits="userSpaceOnUse">
            <circle cx="1.5" cy="1.5" r="0.7" fill="#0E2230" opacity="0.22" />
          </pattern>
          <clipPath id="reveal">
            <rect x="0" y="0" height={H} width={playBoot.current ? 0 : W}>
              {playBoot.current && (
                <animate attributeName="width" from="0" to={W} dur="1.7s" begin="0s" fill="freeze" calcMode="spline" keyTimes="0;1" keySplines="0.6 0 0.2 1" />
              )}
            </rect>
          </clipPath>
        </defs>
        <path d={sphereD} fill="#D5E0DE" />
        <path d={graticuleD} className="graticule" />
        <path d={landD} className="land" />
        <path d={landD} fill="url(#stipple)" />
        <g clipPath="url(#reveal)">
          {lanes.map((l) => {
            const closed = L.closedLanes.has(l.id) || L.closedLanes.has(`${l.b}>${l.a}`);
            const delayed = L.delayedLanes.has(l.id) || L.delayedLanes.has(`${l.b}>${l.a}`);
            return <path key={l.id} d={l.d} className={`lane ${l.mode}${closed ? " closed" : delayed ? " delayed" : ""}`} />;
          })}
        </g>
        {[...ringHubs.entries()].map(([code, sev]) => {
          const xy = geo.xy.get(code);
          if (!xy) return null;
          const r = 20 + sev * 20;
          return (
            <g key={code} className="bloom">
              <circle cx={xy[0]} cy={xy[1]} r={r} fill="url(#hatch)" opacity="0.5" />
              <circle cx={xy[0]} cy={xy[1]} r={r} className="bloom-ring" />
            </g>
          );
        })}
        {children}
        {net.hubs.map((h) => {
          const [x, y] = geo.xy.get(h.code)!;
          const live_ = L.hubs[h.code];
          const util = live_?.util ?? 0;
          const closed = !!live_?.closed;
          const cls = closed ? "closed" : util > 0.88 ? "hot" : util > 0.65 ? "busy" : "";
          const sz = h.tier === "gateway" ? 11 : 8;
          const showLabel = h.tier === "gateway" || h.code === "IDR" || labelHubs?.has(h.code) || selectedHub === h.code || (hover?.kind === "hub" && hover.code === h.code);
          const [dx, dy] = NUDGE[h.code] ?? [8, -8];
          return (
            <g key={h.code} transform={`translate(${x},${y})`}>
            <g
              className={`hub ${cls}${selectedHub === h.code ? " sel" : ""}${playBoot.current ? " boot" : ""}`}
              style={{ ["--d" as string]: `${(x / W) * 1.5}s` }}
              onPointerEnter={(e) => { const r = box.current!.getBoundingClientRect(); setHover({ kind: "hub", code: h.code, x: e.clientX - r.left, y: e.clientY - r.top }); }}
              onPointerLeave={() => setHover((c) => (c?.kind === "hub" ? null : c))}
              onClick={(e) => { e.stopPropagation(); onHub?.(h.code); }}
            >
              <rect className="sq" x={-sz / 2} y={-sz / 2} width={sz} height={sz} />
              {closed && <path className="x" d={`M${-sz / 2 + 1},${-sz / 2 + 1}L${sz / 2 - 1},${sz / 2 - 1}M${sz / 2 - 1},${-sz / 2 + 1}L${-sz / 2 + 1},${sz / 2 - 1}`} />}
              {util > 0.02 && !closed && <rect className="load" x={-sz / 2} y={sz / 2 + 2} width={Math.max(1, sz * util)} height="2.5" />}
              {showLabel && (
                <text className={h.tier === "gateway" || h.code === "IDR" ? "" : "reg"} x={dx} y={dy}>
                  {h.code}
                </text>
              )}
              {h.code === "IDR" && (
                <g className="home-flag"><text x={dx} y={dy + 12}>Indore</text></g>
              )}
              <circle r="14" fill="transparent" />
            </g>
            </g>
          );
        })}
      </svg>
      {parcels && <canvas ref={canvas} aria-hidden="true" />}
      {hoveredHub && hover && (
        <div className="tag tip" style={{ left: hover.x, top: hover.y }}>
          <h3>{hoveredHub.name} <span className="small">{hoveredHub.code}</span></h3>
          <div className="small">{hoveredHub.tier === "gateway" ? "Gateway hub" : "Regional hub"}, sorts {hoveredHub.sort_rate}/h{hoveredHub.port ? ", has a port" : ""}</div>
          {hl && (
            <>
              <div className={`meter${hl.util > 0.88 ? " hot" : ""}`} aria-hidden="true"><i style={{ width: pct(hl.util) }} /></div>
              <div className="small">{pct(hl.util)} busy, {hl.queue} waiting{hl.closed ? ", closed" : hl.mult < 1 ? `, running at ${pct(hl.mult)}` : ""}</div>
            </>
          )}
        </div>
      )}
      {hover?.kind === "parcel" && (
        <div className="tag tip" style={{ left: hover.x, top: hover.y, minWidth: 0 }}>
          <div className="small" style={{ color: "var(--ink)" }}>{hover.text}<br />Click to track</div>
        </div>
      )}
    </div>
  );
}

export const Chart = memo(ChartInner);
