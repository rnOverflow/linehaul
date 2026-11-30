/** A decorative but deterministic barcode derived from the waybill number. */
export function Barcode({ code }: { code: string }) {
  const bars: { x: number; w: number }[] = [];
  let x = 0;
  const widths = [1, 2, 1, 3, 2, 1, 2, 1];
  const seed = [...code].map((c) => c.charCodeAt(0));
  for (let i = 0; i < 46; i++) {
    const w = widths[(seed[i % seed.length] + i * 3) % widths.length];
    if (i % 2 === 0) bars.push({ x, w });
    x += w + (i % 2 === 0 ? 0 : 0) + 1;
  }
  return (
    <svg className="barcode" viewBox={`0 0 ${x} 20`} preserveAspectRatio="none" aria-hidden="true">
      {bars.map((b, i) => <rect key={i} x={b.x} y="0" width={b.w} height="20" fill="#2A1E0F" />)}
    </svg>
  );
}
