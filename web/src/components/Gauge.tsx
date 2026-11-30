import { motion } from "framer-motion";

/** Half-dial for a probability. The needle swings in with a little overshoot. */
export function Gauge({ p }: { p: number }) {
  const R = 78, cx = 100, cy = 92;
  const ang = -90 + Math.min(1, Math.max(0, p)) * 180;
  const pt = (u: number, r = R) => {
    const a = (Math.PI * (1 - u));
    return [cx + r * Math.cos(a), cy - r * Math.sin(a)];
  };
  const seg = (u0: number, u1: number, color: string) => {
    const [x0, y0] = pt(u0), [x1, y1] = pt(u1);
    return <path d={`M${x0},${y0} A${R},${R} 0 0 1 ${x1},${y1}`} stroke={color} strokeWidth="12" fill="none" />;
  };
  return (
    <svg className="gauge" viewBox="0 0 200 112" role="img" aria-label={`Chance of arriving late: ${Math.round(p * 100)} percent`}>
      {seg(0, 0.12, "#2E7D5B")}
      {seg(0.12, 0.35, "#F28C00")}
      {seg(0.35, 1, "#B8352A")}
      {[0, 0.25, 0.5, 0.75, 1].map((u) => {
        const [x0, y0] = pt(u, R + 9), [x1, y1] = pt(u, R + 15);
        return <line key={u} x1={x0} y1={y0} x2={x1} y2={y1} stroke="#2A1E0F" strokeWidth="2" />;
      })}
      <motion.g initial={{ rotate: -90 }} animate={{ rotate: ang }} transition={{ type: "spring", stiffness: 70, damping: 7, mass: 1 }} style={{ originX: `${cx}px`, originY: `${cy}px`, transformBox: "view-box" } as any}>
        <line x1={cx} y1={cy} x2={cx} y2={cy - R + 6} stroke="#0E2230" strokeWidth="4" />
        <rect x={cx - 6} y={cy - 6} width="12" height="12" fill="#0E2230" />
      </motion.g>
      <text x="14" y="108" fontSize="12" fontFamily="Barlow Condensed" fontWeight="600" fill="#5B4224">0%</text>
      <text x="186" y="108" fontSize="12" fontFamily="Barlow Condensed" fontWeight="600" fill="#5B4224" textAnchor="end">100%</text>
    </svg>
  );
}
