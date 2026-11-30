import type { Hub } from "../lib/types";

const REGION_NAME: Record<string, string> = {
  EU: "Europe", NA: "North America", SA: "South America", AF: "Africa", ME: "Middle East", IN: "India",
  EA: "East Asia", JP: "Japan", KR: "Korea", SEA: "South-East Asia", OC: "Oceania",
};

export function HubSelect({ label, value, onChange, hubs, id }: { label: string; value: string; onChange: (v: string) => void; hubs: Hub[]; id: string }) {
  const groups = new Map<string, Hub[]>();
  for (const h of hubs) { if (!groups.has(h.region)) groups.set(h.region, []); groups.get(h.region)!.push(h); }
  return (
    <label className="field" htmlFor={id}>
      <span>{label}</span>
      <select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
        {[...groups.entries()].sort((a, b) => (REGION_NAME[a[0]] ?? a[0]).localeCompare(REGION_NAME[b[0]] ?? b[0])).map(([r, hs]) => (
          <optgroup key={r} label={REGION_NAME[r] ?? r}>
            {hs.sort((a, b) => a.name.localeCompare(b.name)).map((h) => <option key={h.code} value={h.code}>{h.name} ({h.code})</option>)}
          </optgroup>
        ))}
      </select>
    </label>
  );
}
