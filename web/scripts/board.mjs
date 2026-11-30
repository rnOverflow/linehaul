// Generates docs/design-board.html: a static visual-direction board built from the real map projection.
// Run from web/:  node ../scripts/board.mjs
import { geoNaturalEarth1, geoPath, geoGraticule10, geoInterpolate } from "d3-geo";
import { feature } from "topojson-client";
import { readFileSync, writeFileSync } from "node:fs";

const topo = JSON.parse(readFileSync("node_modules/world-atlas/land-110m.json", "utf8"));
const land = feature(topo, topo.objects.land);
const W = 1200, H = 620;
const proj = geoNaturalEarth1().fitExtent([[24, 24], [W - 24, H - 24]], { type: "Sphere" });
const path = geoPath(proj);
const landD = path(land);
const gratD = path(geoGraticule10());
const sphereD = path({ type: "Sphere" });

const hubs = [
  ["LEJ", 12.24, 51.42], ["CVG", -84.66, 39.05], ["HKG", 113.91, 22.31], ["SIN", 103.99, 1.36],
  ["DXB", 55.36, 25.25], ["BOM", 72.87, 19.09], ["IDR", 75.8, 22.72], ["EMA", -1.33, 52.83],
  ["JNB", 28.24, -26.13], ["GRU", -46.47, -23.43], ["SYD", 151.18, -33.94], ["NRT", 140.39, 35.77],
];
const lanes = [
  ["LEJ", "DXB"], ["DXB", "BOM"], ["BOM", "IDR"], ["DXB", "SIN"], ["SIN", "HKG"], ["HKG", "NRT"],
  ["LEJ", "CVG"], ["EMA", "LEJ"], ["CVG", "GRU"], ["LEJ", "JNB"], ["SIN", "SYD"], ["HKG", "LEJ"],
];
const pos = Object.fromEntries(hubs.map(([c, lo, la]) => [c, proj([lo, la])]));
function arc(a, b) {
  const ia = geoInterpolate(hubs.find(h => h[0] === a).slice(1), hubs.find(h => h[0] === b).slice(1));
  const pts = Array.from({ length: 33 }, (_, i) => proj(ia(i / 32)));
  return "M" + pts.map(p => p.map(n => n.toFixed(1)).join(",")).join("L");
}
const laneD = lanes.map(([a, b]) => arc(a, b));
const sq = [[0, 0.35], [1, 0.62], [3, 0.5], [5, 0.2], [6, 0.8], [7, 0.55], [8, 0.4], [11, 0.7]].map(([i, t]) => {
  const [a, b] = lanes[i];
  const ia = geoInterpolate(hubs.find(h => h[0] === a).slice(1), hubs.find(h => h[0] === b).slice(1));
  return proj(ia(t));
});

const svg = `
<svg viewBox="0 0 ${W} ${H}" xmlns="http://www.w3.org/2000/svg" class="chart">
  <defs>
    <pattern id="hatch" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
      <rect width="7" height="7" fill="none"/><line x1="0" y1="0" x2="0" y2="7" stroke="#B8352A" stroke-width="2"/>
    </pattern>
    <pattern id="stipple" width="6" height="6" patternUnits="userSpaceOnUse">
      <circle cx="1.5" cy="1.5" r=".7" fill="#0E2230" opacity=".22"/>
    </pattern>
  </defs>
  <path d="${sphereD}" fill="#D5E0DE"/>
  <path d="${gratD}" fill="none" stroke="#0E2230" stroke-opacity=".16" stroke-width=".6"/>
  <path d="${landD}" fill="#EEF0EA" stroke="#0E2230" stroke-opacity=".55" stroke-width=".7"/>
  <path d="${landD}" fill="url(#stipple)"/>
  ${laneD.map((d, i) => `<path d="${d}" fill="none" stroke="#0E2230" stroke-width="1.3" ${i % 3 === 0 ? 'stroke-dasharray="1 0"' : 'stroke-dasharray="6 4"'} opacity=".8"/>`).join("")}
  <g>
    <circle cx="${pos.HKG[0]}" cy="${pos.HKG[1]}" r="52" fill="url(#hatch)" opacity=".55"/>
    <circle cx="${pos.HKG[0]}" cy="${pos.HKG[1]}" r="52" fill="none" stroke="#B8352A" stroke-width="1.6"/>
  </g>
  ${sq.map(([x, y]) => `<rect x="${x - 5}" y="${y - 5}" width="10" height="10" fill="#F28C00" stroke="#0E2230" stroke-width="1.5"/>`).join("")}
  ${hubs.map(([c]) => `<g transform="translate(${pos[c][0]},${pos[c][1]})">
      <rect x="-5" y="-5" width="10" height="10" fill="#0E2230"/>
      <text x="9" y="-8" class="hubcode">${c}</text></g>`).join("")}
  <g transform="translate(70,540)" class="scale"><rect width="120" height="6" fill="#0E2230"/><rect x="60" width="60" height="6" fill="#EEF0EA" stroke="#0E2230"/>
    <text y="22" font-size="12" fill="#0E2230">0</text><text x="52" y="22" font-size="12" fill="#0E2230">2,500</text><text x="104" y="22" font-size="12" fill="#0E2230">5,000 km</text></g>
</svg>`;

const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Linehaul visual direction</title>
<style>
@font-face{font-family:Barlow;font-weight:400;src:url(../web/node_modules/@fontsource/barlow/files/barlow-latin-400-normal.woff2)}
@font-face{font-family:Barlow;font-weight:600;src:url(../web/node_modules/@fontsource/barlow/files/barlow-latin-600-normal.woff2)}
@font-face{font-family:"Barlow Condensed";font-weight:600;src:url(../web/node_modules/@fontsource/barlow-condensed/files/barlow-condensed-latin-600-normal.woff2)}
@font-face{font-family:"Barlow Condensed";font-weight:700;src:url(../web/node_modules/@fontsource/barlow-condensed/files/barlow-condensed-latin-700-normal.woff2)}
@font-face{font-family:Stencil;src:url(../web/node_modules/@fontsource/saira-stencil-one/files/saira-stencil-one-latin-400-normal.woff2)}
@font-face{font-family:Courier;src:url(../web/node_modules/@fontsource/courier-prime/files/courier-prime-latin-400-normal.woff2)}
@font-face{font-family:Courier;font-weight:700;src:url(../web/node_modules/@fontsource/courier-prime/files/courier-prime-latin-700-normal.woff2)}
:root{--sea:#D5E0DE;--land:#EEF0EA;--ink:#0E2230;--ink-soft:#3D5666;--red:#B8352A;--orange:#F28C00;--green:#2E7D5B;--kraft:#C9A272;--kraft-d:#A97F4E;--label:#F7F7F3;--plate:#14222C}
*{box-sizing:border-box;margin:0}
body{background:#C9D3D1;color:var(--ink);font:400 16px/1.45 Barlow,sans-serif;padding:40px 48px 64px;width:1320px}
h1{font:400 64px/1 Stencil;letter-spacing:.02em}
.sub{font:600 22px "Barlow Condensed";color:var(--ink-soft);margin:8px 0 28px}
.hero{position:relative;background:var(--sea);border:2px solid var(--ink)}
.chart{display:block;width:100%}
.hubcode{font:400 13px Stencil;fill:#0E2230;paint-order:stroke;stroke:#EEF0EA;stroke-width:3px}
.tag{background:var(--label);border:2px solid var(--ink);clip-path:polygon(0 0,calc(100% - 26px) 0,100% 26px,100% 100%,0 100%);position:relative}
.tag::after{content:"";position:absolute;top:9px;right:10px;width:9px;height:9px;border-radius:50%;background:var(--sea);border:1.5px solid var(--ink)}
.hero .tag{position:absolute;left:28px;top:28px;width:330px;padding:16px 18px 14px}
.tag h3{font:700 20px "Barlow Condensed";margin-bottom:10px}
.flaps{display:flex;gap:4px;margin:2px 0 4px}
.flap{background:var(--plate);color:#F2EFE4;font:400 34px/1 Stencil;width:30px;height:46px;display:grid;place-items:center;position:relative}
.flap::after{content:"";position:absolute;left:0;right:0;top:50%;height:1.5px;background:#000;opacity:.7}
.kpi{display:flex;justify-content:space-between;align-items:flex-end;margin-bottom:10px}
.kpi small{font:600 14px "Barlow Condensed";color:var(--ink-soft);display:block}
.ticker{position:absolute;left:0;right:0;bottom:0;background:var(--plate);color:#F2EFE4;font:600 15px "Barlow Condensed";padding:8px 16px;white-space:nowrap;overflow:hidden;border-top:2px solid var(--ink)}
.ticker b{color:var(--orange);font-weight:700}.ticker i{color:#ff8c80;font-style:normal;font-weight:700}
.hazard{height:10px;background:repeating-linear-gradient(135deg,var(--ink) 0 10px,var(--orange) 10px 20px)}
.grid{display:grid;grid-template-columns:1.1fr 1fr;gap:28px;margin-top:28px}
h2{font:700 26px "Barlow Condensed";margin:0 0 12px}
.sw{display:grid;grid-template-columns:repeat(4,1fr);gap:10px}
.sw div{height:92px;padding:8px 10px;font:600 14px/1.25 "Barlow Condensed";border:2px solid var(--ink);display:flex;flex-direction:column;justify-content:flex-end}
.type{background:var(--label);border:2px solid var(--ink);padding:18px 20px}
.type .big{font:400 44px/1 Stencil}
.type .cond{font:700 30px/1.1 "Barlow Condensed";margin-top:10px}
.type .body{margin-top:8px;max-width:46ch}
.way{background:var(--kraft);border:2px solid var(--kraft-d);padding:18px 20px;font:400 15px/1.6 Courier;position:relative;box-shadow:6px 6px 0 var(--kraft-d)}
.way h3{font:700 22px "Barlow Condensed";margin-bottom:6px}
.way .row{display:flex;justify-content:space-between;border-bottom:1.5px dashed var(--kraft-d)}
.stamp{position:absolute;right:20px;top:46px;border:3px solid var(--red);color:var(--red);font:700 22px "Barlow Condensed";padding:2px 12px;transform:rotate(-8deg);letter-spacing:.04em;opacity:.9}
.bars{height:36px;margin-top:10px;background:repeating-linear-gradient(90deg,var(--ink) 0 2px,transparent 2px 4px,var(--ink) 4px 5px,transparent 5px 9px,var(--ink) 9px 12px,transparent 12px 14px)}
.cards{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-top:14px}
.rc{background:var(--label);border:2px solid var(--ink);padding:10px 12px}
.rc.sel{outline:4px solid var(--orange);outline-offset:-2px}
.rc b{font:700 18px "Barlow Condensed"}
.rc div{font:600 14px "Barlow Condensed";color:var(--ink-soft)}
.motion{columns:2;column-gap:28px;margin-top:6px}
.motion p{break-inside:avoid;margin-bottom:8px}
.motion b{font-weight:600}
</style></head><body>
<h1>LINEHAUL</h1>
<div class="sub">Visual direction. A shipping chart with parcel-label panels, not a dashboard template.</div>

<div class="hero">${svg}
  <div class="tag"><h3>Network right now</h3>
    <div class="kpi"><div><small>Parcels in transit</small><div class="flaps"><span class="flap">1</span><span class="flap">8</span><span class="flap">4</span><span class="flap">2</span></div></div>
    <div style="text-align:right"><small>On time</small><div class="flaps" style="justify-content:flex-end"><span class="flap">9</span><span class="flap">2</span><span class="flap" style="width:20px;font-size:22px">%</span></div></div></div>
    <div class="hazard"></div>
  </div>
  <div class="tag" style="position:absolute;right:28px;top:300px;left:auto;width:250px;padding:14px 16px;border-color:var(--red)">
    <h3 style="color:var(--red)">Typhoon at HKG</h3><div style="font:600 15px 'Barlow Condensed'">Sort capacity down 70%.<br>212 parcels re-routed via SIN and NRT.</div></div>
  <div class="ticker"><b>LH4471209</b> sorted at DXB &nbsp;&nbsp; <b>LH4470815</b> departed LEJ for CVG &nbsp;&nbsp; <i>LH4468230</i> re-routed HKG to SIN &nbsp;&nbsp; <b>LH4469002</b> delivered at IDR</div>
</div>

<div class="grid">
  <div>
    <h2>Palette. Named after what you find on a freight dock.</h2>
    <div class="sw">
      <div style="background:var(--sea)">Chart sea<br>#D5E0DE</div>
      <div style="background:var(--land)">Chart land<br>#EEF0EA</div>
      <div style="background:var(--ink);color:#fff">Marine ink<br>#0E2230</div>
      <div style="background:var(--plate);color:#fff">Flap plate<br>#14222C</div>
      <div style="background:var(--orange)">Hi-vis orange<br>#F28C00</div>
      <div style="background:var(--red);color:#fff">Container red<br>#B8352A</div>
      <div style="background:var(--green);color:#fff">Container green<br>#2E7D5B</div>
      <div style="background:var(--kraft)">Kraft<br>#C9A272</div>
    </div>
    <h2 style="margin-top:26px">Type</h2>
    <div class="type"><div class="big">IDR  LEJ  HKG</div>
      <div class="cond">Barlow Condensed for headings and numbers</div>
      <div class="body">Barlow for reading text: the DIN lineage of road signs and shipping labels. Stencil is kept for hub codes and big counters, the way containers are marked. Courier Prime appears only on the carbon-copy waybill.</div></div>
    <h2 style="margin-top:26px">Motion, used with intent</h2>
    <div class="motion">
      <p><b>On load, once:</b> lanes draw themselves, hubs drop in from the west to the east.</p>
      <p><b>Always on:</b> parcels glide along arcs. That is the data itself.</p>
      <p><b>On change:</b> KPI digits flip like a split-flap, only the digits that changed.</p>
      <p><b>On action:</b> a disruption blooms as a red hatch ring and affected lanes go dashed.</p>
      <p><b>In the Tracker:</b> each event lands with a rubber stamp.</p>
      <p><b>Reduced motion:</b> all of it off. State changes become instant.</p>
    </div>
  </div>
  <div>
    <h2>Tracker. Kraft waybill with a stamped timeline.</h2>
    <div class="way"><h3>Waybill LH4468230</h3>
      <div class="stamp">RE-ROUTED</div>
      <div class="row"><span>From</span><span>Indore IDR</span></div>
      <div class="row"><span>To</span><span>Cincinnati CVG</span></div>
      <div class="row"><span>Service</span><span>Express, 48 h</span></div>
      <div class="row"><span>Weight</span><span>12.4 kg</span></div>
      <div class="row"><span>Late risk</span><span><b>38%</b> (rain at HKG, sorter 91% busy)</span></div>
      <div class="bars"></div></div>
    <h2 style="margin-top:26px">Route Lab. Three real trade-offs, side by side.</h2>
    <div class="cards">
      <div class="rc sel"><b>Fastest</b><div>31 h<br>$41.20<br>7.9 kg CO2</div></div>
      <div class="rc"><b>Cheapest</b><div>58 h<br>$18.60<br>3.1 kg CO2</div></div>
      <div class="rc"><b>Greenest</b><div>66 h<br>$21.90<br>1.4 kg CO2</div></div>
    </div>
    <div class="hazard" style="margin-top:22px"></div>
    <p style="margin-top:10px;font:600 15px 'Barlow Condensed';color:var(--ink-soft)">Hazard stripe is reserved for disruptions and deadlines at risk. Squares are parcels. Dashed lines are air lanes, solid lines are road.</p>
  </div>
</div>
</body></html>`;
writeFileSync("../docs/design-board.html", html);
console.log("ok", html.length);
