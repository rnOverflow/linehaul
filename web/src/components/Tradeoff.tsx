import type { RouteOption } from "../lib/types";
import { duration, usd } from "../lib/format";

/** Every route as a square: further right is slower, higher is dearer, bigger emits more CO2. */
export function Tradeoff({ options, selected, onSelect }: { options: RouteOption[]; selected: number; onSelect: (i: number) => void }) {
  const W = 340, H = 190, L = 44, R = 12, T = 12, B = 34;
  if (options.length < 2) return null;
  const lx = options.map((o) => Math.log10(Math.max(o.transit_h, 1)));
  const minX = Math.min(...lx), maxX = Math.max(...lx);
  const costs = options.map((o) => o.cost);
  const minY = Math.min(...costs) * 0.9, maxY = Math.max(...costs) * 1.08;
  const maxC = Math.max(...options.map((o) => o.co2)) || 1;
  const px = (v: number) => L + ((v - minX) / (maxX - minX || 1)) * (W - L - R - 14) + 7;
  const py = (v: number) => T + (1 - (v - minY) / (maxY - minY || 1)) * (H - T - B);
  const ticks = [6, 12, 24, 48, 96, 240, 720].filter((t) => Math.log10(t) >= minX - 0.05 && Math.log10(t) <= maxX + 0.05);
  return (
    <div className="tradeoff-wrap"><svg className="tradeoff" viewBox={`0 0 ${W} ${H}`} role="group" aria-label="Trade-off between transit time and cost">
      <line x1={L} y1={H - B} x2={W - R} y2={H - B} stroke="#0E2230" strokeWidth="1.5" />
      <line x1={L} y1={T} x2={L} y2={H - B} stroke="#0E2230" strokeWidth="1.5" />
      {ticks.map((t) => (
        <g key={t}>
          <line x1={px(Math.log10(t))} x2={px(Math.log10(t))} y1={H - B} y2={H - B + 4} stroke="#0E2230" />
          <text x={px(Math.log10(t))} y={H - B + 15} textAnchor="middle">{duration(t)}</text>
        </g>
      ))}
      {[0, 0.5, 1].map((u) => {
        const v = minY + (maxY - minY) * u;
        return <g key={u}><line x1={L - 4} x2={L} y1={py(v)} y2={py(v)} stroke="#0E2230" /><text x={L - 6} y={py(v) + 4} textAnchor="end">{usd(v)}</text></g>;
      })}
      <text x={(L + W - R) / 2} y={H - 4} textAnchor="middle">Transit time, log scale</text>
      {options.map((o, i) => {
        const s = 8 + 12 * Math.sqrt(o.co2 / maxC);
        const sel = i === selected;
        return (
          <g key={i} className="pt" onClick={() => onSelect(i)} role="button" tabIndex={0} aria-label={`Route ${i + 1}: ${duration(o.transit_h)}, ${usd(o.cost)}`} onKeyDown={(e) => e.key === "Enter" && onSelect(i)}>
            <rect x={px(lx[i]) - s / 2} y={py(o.cost) - s / 2} width={s} height={s} fill={sel ? "#F28C00" : "#F7F7F3"} stroke="#0E2230" strokeWidth={sel ? 3 : 1.6} />
          </g>
        );
      })}
    </svg></div>
  );
}
