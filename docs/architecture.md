# Architecture

## The simulation loop

`Simulator.run_until(t)` pops the next event off a heap and dispatches it. There is no fixed time step.

```
gen ──► create_shipment ──► ARRIVED_HUB ──► hub queue ──► sort_done ──► SORTED ──► depart
                                  ▲                                               │
                                  └──────────────── arrive ◄── DEPARTED ◄─────────┘
```

- **Hubs** are single FIFO sorters with a finite rate. An outage multiplies the rate; a closure sets it to
  zero and the queue waits until the hub reopens.
- **Lanes** depart on a timetable and carry a limited number of parcels per departure. A full departure
  emits `HELD` and the parcel takes the next one.
- **Disruptions** are expanded into primitive effects (hub rate multipliers, closed lanes and hubs, lane
  delays). Every start or end bumps an `epoch`.
- **Re-planning** is lazy. A parcel compares its plan's epoch with the world's epoch at each decision point
  (after sorting, before departing). Only parcels that actually look and find a blocked or clearly faster
  route (3 h gain) emit `REROUTED`. This keeps normal runs cheap and avoids plans flapping.

## Routing

| Function | Use |
|---|---|
| `earliest_arrival` | exact fastest route, accounting for timetables and hub queues |
| `shortest_path` | Dijkstra, or A* with an admissible great-circle heuristic |
| `k_shortest` | Yen's algorithm, loopless alternatives |
| `pareto_routes` | sweep time/cost/CO2 blends, time each candidate for real, keep the non-dominated set |

A parcel in a closed hub may leave it, but nothing may enter or pass through one (`Conditions.lane_open`).

## Event ledger

`EventStore` keeps a bounded global tail, a per-parcel index, and a running SHA-256 over every event, which
is what the determinism test compares. `fold(events)` rebuilds a `ShipmentView`. The log can be dumped to
SQLite and replayed.

## Delay-risk model

Each parcel is sampled when created and at every hub, with only what was knowable then: remaining plan and
time left, queue backlog and utilisation along the route, how many disrupted hubs or lanes it touches, service
level and time of day. The label is whether it finally missed its deadline. Training runs every parcel to
completion (a drain phase), otherwise slow sea freight would be silently dropped and the late rate biased.
Explanations use occlusion: replace one feature with its median and see how far the risk moves.

## Live feed

One `Runner` owns the simulator and advances it on a 5 Hz tick. The WebSocket sends a `full` snapshot on
connect, then `tick` messages carrying only new departures, hub load, disruptions and ticker lines. The
browser animates each flight itself from `(lane, departure, arrival)` and an extrapolated clock, so motion
stays smooth at 60 fps while the server sends a few kilobytes a second.

All endpoints are `async def`, so the single simulator is only touched from the event loop thread and needs
no locks. Model training runs in a worker thread and never touches it.

## How this would scale

This is a single-process teaching system. A production version would put the event ledger on a log such as
Kafka (the event model already fits), partition simulation or routing by region, keep timetables and hub
state in a database, and serve read models (tracking pages) from projections of the ledger.
