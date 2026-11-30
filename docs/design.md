# LINEHAUL — design

*A control tower for a global parcel network: routing, live simulation, delay prediction.*

Built as a portfolio project for the DHL IT Services Associate Trainee role (Campus Recruitment 2027,
Indore). All data is synthetic and illustrative. No DHL logos, assets or internal data are used.

## 1. Why this project

The job brief asks for six things. Each one maps to a part of the build:

| Brief says | Linehaul shows it with |
|---|---|
| "Apply data analysis, design, and modeling techniques to manage and enhance data structures" | Typed network graph model, event-sourced ledger, projections, SQLite persistence |
| "Design, code, test, document, and refine programs… troubleshoot and debug" | Python engine with unit, property-based and replay-determinism tests; CI; docs; a debugging write-up in `docs/engineering-notes.md` |
| "Key business products, services, and processes" | Express vs economy service levels, SLAs, hubs, sort capacity, linehaul schedules, customs-free simplification noted as a non-goal |
| "Software engineering principles and formal methods (a plus)" | Invariants stated and checked (conservation of parcels, FIFO property of the time-dependent graph, monotone clocks), property tests |
| "New technologies" | Live WebSocket streaming, a trained delay-risk model, GPU-free ML served online |
| "Problem solving, aptitude, adaptability" | Multi-objective routing, disruption re-planning |

Anti-goals (would be a failure even if it runs):
- Looking like a generic "AI dashboard" (purple gradients, glass cards, glow, sparkle icons).
- A pretty front end over fake numbers. Every number on screen must come from the engine.
- A black box. Every algorithm is small enough to be explained at a whiteboard.

## 2. Product

Three screens, one engine.

1. **Tower** — live map of the network. Parcels move along lanes, hubs queue up, a split-flap board shows
   KPIs (in transit, delivered, on-time %, avg dwell). You can drop disruptions (typhoon at HKG, strike at
   LEJ, airspace closure) and watch the network re-plan.
2. **Route Lab** — pick origin, destination, weight, deadline. Get the **Pareto front** of routes over
   transit time, cost and CO₂, drawn on the map, with the fastest / cheapest / greenest labelled.
3. **Tracker** — look up any parcel. Waybill-style event timeline (stamped), delay-risk score with the
   factors that drive it, plus the route as planned versus as flown.

## 3. Engine (Python)

| Module | Job | Core idea |
|---|---|---|
| `network.py` | Hubs, lanes, schedules | Deterministic graph of 37 hubs from real coordinates; air, road and sea lanes with cost and CO₂ derived from distance |
| `routing.py` | Routes | Schedule-aware time-dependent Dijkstra, A* (static), Yen's k-shortest, Pareto filtering |
| `events.py` | Ledger | Append-only events; shipment state is a *fold* of its events (event sourcing) |
| `sim.py` | World | Discrete-event simulation: Poisson demand, finite hub sort capacity, scheduled departures, lane capacity, disruptions, re-routing |
| `predict.py` | Risk | Gradient-boosted classifier trained on simulated history; occlusion-based explanations |
| `api.py` | Surface | FastAPI REST + WebSocket live feed |

Invariants (each one is a test):
- Time never goes backwards in the event log.
- Every created parcel is in exactly one of: in a hub queue, in flight, delivered.
- A* returns the same cost as Dijkstra.
- Time-dependent arrival is FIFO: leaving later never arrives earlier.
- Same seed produces a byte-identical event log.
- A path from `evaluate_path` has legs that chain (leg *i* ends where leg *i+1* starts, times ascend).

## 4. Approaches considered

**A. Dashboard over random data.** Fast, but fails the "not a black box / not fake" anti-goal. Rejected.

**B. Real discrete-event engine plus thin UI, single process.** *Chosen.* Everything the UI shows is a
projection of the event log. One `docker compose up`. Easy to test and to explain in an interview.

**C. Microservices with Kafka and Postgres.** Closest to production. Overkill for one person, and
infrastructure would eat the time that should go into algorithms. Kept as a talking point in
`docs/architecture.md` ("how this would scale").

## 5. Stack — my calls

- Backend: Python 3.13, FastAPI, numpy, scikit-learn, SQLite (stdlib). pytest + hypothesis.
- Front end: Vite + React + TypeScript, d3-geo (projection only), Framer Motion, self-hosted fonts.
- Packaging: Docker Compose, GitHub Actions CI.

## 6. Visual identity: a shipping chart with parcel-label panels

Revised after a self-review. The first plan (bone paper, warm ink, yellow accent, hairline rules, mono data
labels) matched the stock "generated" look, so it was dropped. See `docs/design-board.png`.

- **Concept**: the Tower is a printed nautical and aeronautical chart. Panels are luggage tags with one
  clipped corner and a punch hole. The Tracker is a kraft carbon-copy waybill. Counters are split-flaps.
- **Palette** (named after freight docks): chart sea `#D5E0DE`, chart land `#EEF0EA`, marine ink `#0E2230`,
  flap plate `#14222C`, hi-vis orange `#F28C00` (parcels), container red `#B8352A` (disruption, late),
  container green `#2E7D5B` (on time), kraft `#C9A272` (waybill). No purple, gradients or glow.
- **Type**: Barlow Condensed (headings, numbers), Barlow (text), Saira Stencil (hub codes, big counters),
  Courier Prime (waybill only). Sentence case. No all-caps eyebrows, no arrow buttons.
- **Shapes**: parcels are squares. Air lanes dashed, road lanes solid. Hazard stripes appear only for
  disruptions and deadlines at risk.
- **Motion** (all off under `prefers-reduced-motion`): one orchestrated load (lanes draw, hubs drop in west
  to east); parcels glide on arcs because that is the data; split-flap flips only on changed digits;
  disruption blooms as a red hatch ring; rubber-stamp landing for Tracker events; Route Lab routes draw in
  staggered when the query returns.

## 7. Non-goals

Customs, real carrier APIs, authentication, multi-tenant data, mobile-first layout (it must not break on a
phone, but the Tower is designed for a laptop).

## 8. Build order

1. Network and routing, with tests.
2. Event store and simulator, with invariant tests.
3. Delay-risk model trained from simulation.
4. API and live feed.
5. Front end: design system, Tower, Route Lab, Tracker, motion.
6. Packaging, CI, docs, screenshots, end-to-end check in a real browser.

## 9. Status

Built as designed, with two changes made along the way: a **sea** mode was added so the Pareto front has a
real trade-off (see `engineering-notes.md`), and the visual direction was revised before any UI was written.
The load planner (bin packing) listed in early ideas was cut to keep the engine focused.
