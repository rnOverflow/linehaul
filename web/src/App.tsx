import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError } from "./lib/api";
import { clockShort } from "./lib/format";
import { Geometry } from "./lib/geo";
import { live, useLive } from "./lib/live";
import type { NetworkData } from "./lib/types";
import { RouteLab } from "./views/RouteLab";
import { Tower } from "./views/Tower";
import { Tracker } from "./views/Tracker";

type Route = { view: "tower" | "route" | "track"; id: string | null; query: URLSearchParams };

function parse(hash: string): Route {
  const [path, qs = ""] = hash.replace(/^#\/?/, "").split("?");
  const [view, arg] = path.split("/");
  const query = new URLSearchParams(qs);
  if (view === "route") return { view: "route", id: null, query };
  if (view === "track") return { view: "track", id: arg ? decodeURIComponent(arg) : null, query };
  return { view: "tower", id: null, query };
}

const SPEEDS = [0.5, 1, 2, 4, 8];

export default function App() {
  const L = useLive();
  const [net, setNet] = useState<NetworkData | null>(null);
  const [loadErr, setLoadErr] = useState<string | null>(null);
  const [route, setRoute] = useState<Route>(() => parse(location.hash));
  const [shutter, setShutter] = useState(0);
  const first = useRef(true);

  useEffect(() => {
    live.start();
    api.network().then(setNet).catch((e) => setLoadErr(e instanceof ApiError ? e.message : "Could not load the network."));
  }, []);

  useEffect(() => {
    const on = () => setRoute(parse(location.hash));
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);

  // One orchestrated moment between views: a conveyor shutter.
  const view = route.view;
  useEffect(() => { if (first.current) { first.current = false; return; } setShutter((n) => n + 1); }, [view]);

  const go = useCallback((h: string) => { location.hash = h; }, []);
  const geo = useMemo(() => (net ? new Geometry(net.hubs) : null), [net]);

  const setSpeed = (speed: number) => { live.patchControl({ speed }); void api.control({ speed }); };
  const togglePause = () => { const paused = !L.paused; live.patchControl({ paused }); void api.control({ paused }); };

  const nav: [Route["view"], string, string][] = [["tower", "Tower", "#/tower"], ["route", "Route lab", "#/route"], ["track", "Tracker", "#/track"]];

  return (
    <div className="app">
      <header className="bar">
        <a className="logo" href="#/tower" style={{ color: "inherit", textDecoration: "none" }} aria-label="Linehaul home"><i /> <span>LINEHAUL</span></a>
        <nav className="nav" aria-label="Views">
          {nav.map(([v, label, h]) => <button key={v} aria-current={route.view === v ? "page" : undefined} onClick={() => go(h)}>{label}</button>)}
        </nav>
        <div className="bar-right">
          <span className={`status${L.connected ? "" : " off"}`} role="status"><i /><span>{L.connected ? "Live" : "Reconnecting"}</span></span>
          <span className="seg" role="group" aria-label="Simulation speed">
            <button aria-pressed={L.paused} onClick={togglePause} aria-label={L.paused ? "Resume" : "Pause"}>{L.paused ? "Resume" : "Pause"}</button>
            {SPEEDS.map((s) => <button key={s} aria-pressed={!L.paused && L.speed === s} onClick={() => { if (L.paused) togglePause(); setSpeed(s); }}>{s}x</button>)}
          </span>
          <span className="clock" aria-label="Simulated time">{clockShort(live.simNow())}</span>
        </div>
      </header>
      <main className="stage">
        {loadErr && <div className="tag alert" style={{ margin: 20, maxWidth: 480 }}><h3>Can't reach the server</h3><div className="err">{loadErr}</div></div>}
        {!net && !loadErr && <div className="empty" style={{ padding: 20 }}>Loading the network...</div>}
        {net && geo && route.view === "tower" && <Tower net={net} geo={geo} go={go} />}
        {net && geo && route.view === "route" && <RouteLab net={net} geo={geo} query={route.query} />}
        {net && geo && route.view === "track" && <Tracker net={net} geo={geo} id={route.id} go={go} />}
        <div key={shutter} className={`shutter${shutter ? " run" : ""}`} aria-hidden="true">
          {Array.from({ length: 8 }, (_, i) => <i key={i} style={{ ["--i" as string]: i }} />)}
        </div>
      </main>
    </div>
  );
}
