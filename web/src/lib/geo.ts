import { geoGraticule10, geoInterpolate, geoNaturalEarth1, geoPath } from "d3-geo";
import { feature } from "topojson-client";
import land110 from "world-atlas/land-110m.json";
import type { Hub } from "./types";

export const W = 1200;
export const H = 620;

// Centre the map a little east of Greenwich so Europe, Africa, Asia and the Indian subcontinent sit together.
export const projection = geoNaturalEarth1().rotate([-12, 0]).fitExtent([[16, 16], [W - 16, H - 16]], { type: "Sphere" });
const pathGen = geoPath(projection);
const land = feature(land110 as any, (land110 as any).objects.land) as any;
export const landD = pathGen(land) ?? "";
export const graticuleD = pathGen(geoGraticule10()) ?? "";
export const sphereD = pathGen({ type: "Sphere" } as any) ?? "";

export type XY = [number, number];
export const hubXY = (h: Pick<Hub, "lat" | "lon">): XY => projection([h.lon, h.lat]) as XY;

export type Polyline = { pts: XY[]; cum: number[]; total: number; jump: boolean[] };

/** A great-circle arc projected to the map. Segments that wrap across the map edge are flagged as jumps. */
export function arc(a: Hub, b: Hub, n = 48): Polyline {
  const interp = geoInterpolate([a.lon, a.lat], [b.lon, b.lat]);
  const pts: XY[] = [];
  for (let i = 0; i <= n; i++) pts.push(projection(interp(i / n)) as XY);
  const cum = [0];
  const jump: boolean[] = [];
  for (let i = 1; i < pts.length; i++) {
    const dx = pts[i][0] - pts[i - 1][0], dy = pts[i][1] - pts[i - 1][1];
    const j = Math.abs(dx) > W * 0.45;
    jump.push(j);
    cum.push(cum[i - 1] + (j ? 0 : Math.hypot(dx, dy)));
  }
  return { pts, cum, total: cum[cum.length - 1], jump };
}

export function reverse(p: Polyline): Polyline {
  const pts = [...p.pts].reverse();
  const jump = [...p.jump].reverse();
  const cum = [0];
  for (let i = 1; i < pts.length; i++) {
    const dx = pts[i][0] - pts[i - 1][0], dy = pts[i][1] - pts[i - 1][1];
    cum.push(cum[i - 1] + (jump[i - 1] ? 0 : Math.hypot(dx, dy)));
  }
  return { pts, cum, total: cum[cum.length - 1], jump };
}

/** Point at fraction f (0..1) of the visible arc length. */
export function pointAt(p: Polyline, f: number): XY {
  if (f <= 0) return p.pts[0];
  if (f >= 1) return p.pts[p.pts.length - 1];
  const target = f * p.total;
  let lo = 0, hi = p.cum.length - 1;
  while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (p.cum[mid] <= target) lo = mid; else hi = mid; }
  if (p.jump[lo]) return p.pts[hi];
  const span = p.cum[hi] - p.cum[lo] || 1;
  const u = (target - p.cum[lo]) / span;
  return [p.pts[lo][0] + (p.pts[hi][0] - p.pts[lo][0]) * u, p.pts[lo][1] + (p.pts[hi][1] - p.pts[lo][1]) * u];
}

/** SVG path data for an arc, restarting after each wrap-around jump. */
export function toPath(p: Polyline): string {
  let d = `M${p.pts[0][0].toFixed(1)},${p.pts[0][1].toFixed(1)}`;
  for (let i = 1; i < p.pts.length; i++) {
    d += `${p.jump[i - 1] ? "M" : "L"}${p.pts[i][0].toFixed(1)},${p.pts[i][1].toFixed(1)}`;
  }
  return d;
}

export class Geometry {
  private cache = new Map<string, Polyline>();
  hubs = new Map<string, Hub>();
  xy = new Map<string, XY>();
  constructor(hubs: Hub[]) {
    for (const h of hubs) { this.hubs.set(h.code, h); this.xy.set(h.code, hubXY(h)); }
  }
  /** Polyline for a directed lane id like "LEJ>CVG" (or any pair of hub codes). */
  lane(a: string, b: string): Polyline {
    const key = `${a}>${b}`;
    let p = this.cache.get(key);
    if (!p) {
      if (a < b) p = arc(this.hubs.get(a)!, this.hubs.get(b)!);
      else p = reverse(this.lane(b, a));
      this.cache.set(key, p);
    }
    return p;
  }
}
