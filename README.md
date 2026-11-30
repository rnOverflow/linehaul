# LINEHAUL

A control tower for a global parcel network. It plans routes, simulates thousands of parcels moving through
37 hubs, lets you break things (a typhoon, a strike, a closed airspace), and predicts which parcels will
arrive late.

Built as a portfolio project for the DHL IT Services Associate Trainee role (Campus Recruitment 2027,
Indore). It is an independent project: all data is synthetic, it uses no DHL logos or internal data, and
it is not affiliated with DHL.

![The Tower during a strike at Leipzig](docs/screenshots/tower-typhoon.png)

## Run it

You need Python 3.11+ and Node 22.

```bash
make install   # venv, Python packages, npm packages
make train     # trains the delay-risk model (about a minute, once)
make serve     # builds the web app and serves everything on http://localhost:8000
```

For development, run `make api` and `make web` in two terminals and open http://localhost:5173.
`make test` runs the backend tests and the web type-check.
`docker compose up` builds the same thing as one image (see the note on Docker below).

## What you can do

**Tower** is the live map. Parcels glide along their lanes, hubs fill up, and the counters flip like a
departure board. Start a scenario, such as a typhoon at Hong Kong, and watch affected lanes turn orange or
red while parcels re-route. Click any parcel to follow it.

**Route lab** finds the routes that nothing else beats on transit time, cost and CO2 together (the Pareto
front). From Indore to Cincinnati that is a 28-hour flight at $129 and 83 kg of CO2, or a sea-and-road
route that takes 23 days, costs $13 and emits 3.5 kg. The routes respect whatever is broken right now.

**Tracker** is a carbon-copy waybill for any parcel: its full event history, planned route against flown
route, and a calibrated chance of arriving late with the factors behind it.

| | |
|---|---|
| ![Route lab](docs/screenshots/route-lab.png) | ![Tracker](docs/screenshots/tracker.png) |

## How it works

```
 FastAPI  ──  REST + WebSocket  ──  React/TypeScript front end (SVG chart, canvas parcels)
    │
    ├── sim.py      discrete-event simulator: demand, hub sorters, scheduled lanes, disruptions, re-planning
    ├── routing.py  time-dependent Dijkstra, A*, Yen's k-shortest paths, Pareto filtering
    ├── events.py   append-only event ledger; a parcel's state is a fold of its events
    ├── predict.py  gradient-boosted delay-risk model trained on simulated history
    └── network.py  37 real hub locations; air, road and sea lanes derived from distance
```

Design decisions worth knowing about:

- **Event sourcing.** Nothing stores a parcel's status directly. The simulator emits events and the status
  is a fold of them. A test asserts that live state equals the fold for every parcel after a disrupted run.
- **Schedule-aware routing.** Lanes depart on timetables, so the planner waits for departures. The graph is
  FIFO (leaving later never arrives earlier), which is what makes plain Dijkstra correct. A property test
  checks it.
- **Deterministic simulation.** The same seed produces a byte-identical event log, so any run can be replayed
  and any bug reproduced.
- **Honest model evaluation.** The model trains on some simulation seeds and is scored on seeds it has never
  seen, so no parcel and no world state leaks across the split.

More detail: [`docs/architecture.md`](docs/architecture.md), [`docs/design.md`](docs/design.md) (the original
design and visual direction) and [`docs/engineering-notes.md`](docs/engineering-notes.md) (bugs found and how).

## Results

Measured on this repository, not estimated:

| | |
|---|---|
| Tests | 50 passing: unit, property-based (Hypothesis) and API tests, about 20 s |
| Simulator speed | about 10,000 parcels over 7 simulated days in 1.5 s |
| Delay model, held-out seeds | AUC 0.907 (slack-only baseline 0.810), Brier 0.051 (always predicting the base rate 0.084) |
| Delay model calibration | predicted and observed late rates agree within a few points in every decile |
| Training set | 389,768 rows from 14 seeds; tested on 55,839 rows from 2 other seeds, 9.2% of them late |

The model is only as good as the simulator it learned from. It shows the method works end to end; it says
nothing about real DHL traffic.

## Limits, stated plainly

- The network, capacities, prices and emissions are illustrative numbers derived from distance.
- No customs, weight limits, aircraft types or driver hours are modelled.
- The Docker image has not been built in the environment this was written in (no Docker daemon). Every step
  it runs was run by hand: the web build, the pip install and the model training.
- Front-end behaviour was checked in a real browser (Chromium via Playwright) at desktop and phone sizes,
  but there is no automated front-end test suite yet.

## Layout

```
backend/linehaul/   engine and API          backend/tests/   50 tests
web/src/            front end               docs/            design, architecture, notes, screenshots
```
