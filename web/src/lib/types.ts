export type Hub = {
  code: string; name: string; country: string; region: string;
  lat: number; lon: number; tier: "gateway" | "regional"; port: boolean; sort_rate: number;
};
export type Lane = { id: string; a: string; b: string; mode: "air" | "road" | "sea"; km: number; hours: number; headway_h: number; capacity: number };
export type Scenario = { id: string; title: string; duration_h: number };
export type NetworkData = { hubs: Hub[]; lanes: Lane[]; services: string[]; scenarios: Scenario[] };

export type Flight = { id: string; lane: string; a: string; b: string; mode: string; dep: number; arr: number; svc: "X" | "E" | "F"; rr: boolean };
export type Kpis = {
  created: number; delivered: number; in_transit: number; in_hubs: number;
  on_time_pct: number; reroutes: number; held: number; avg_transit_h: number;
};
export type HubLive = { queue: number; util: number; mult: number };
export type Disruption = {
  id: number; kind: string; target: string; label: string; severity: number;
  start_t: number; end_t: number; hubs: string[]; lanes: string[]; active: boolean;
};
export type TickerMsg = { t: number; kind: string; prio: number; text: string; id: string | null };

export type Leg = { lane: string; a: string; b: string; mode: "air" | "road" | "sea"; km: number; dep_t: number; arr_t: number };
export type RouteOption = {
  nodes: string[]; depart_t: number; arrive_t: number; transit_h: number; cost: number; co2: number;
  legs: Leg[]; labels: string[]; meets_deadline: boolean;
};
export type RouteResponse = { t0: number; origin: string; dest: string; weight_kg: number; deadline_t: number | null; options: RouteOption[] };

export type TimelineEvent = {
  t: number; kind: string; shipment: string | null; hub: string | null; lane: string | null;
  data: Record<string, any>;
};
export type RiskFactor = { feature: string; value: number; effect: number; text: string };
export type ShipmentView = {
  id: string; origin: string; dest: string; service: "EXPRESS" | "ECONOMY" | "FREIGHT"; weight_kg: number;
  status: "queued" | "waiting" | "in_flight" | "delivered" | "stuck"; location: string | null; lane: string | null;
  created_t: number; deadline_t: number; delivered_t: number | null; on_time: boolean | null; reroutes: number;
  plan: string[]; plan_original: string[]; planned_transit_h: number; planned_cost: number | null; planned_co2: number | null;
  dep_t: number | null; arr_t: number | null;
  flown: { a: string; b: string; dep: number; arr: number; mode: string; lane: string }[];
  risk: { p: number; explain: RiskFactor[] } | null; now: number; names: Record<string, string>;
  timeline: TimelineEvent[];
};
export type ShipmentRow = { id: string; origin: string; dest: string; service: string; status: string; reroutes: number; created_t: number; deadline_t: number };
export type ModelInfo = {
  status: string; auc?: number; auc_slack_only?: number; brier?: number; brier_constant?: number;
  late_rate_test?: number; rows_train?: number; rows_test?: number; seeds_train?: number; seeds_test?: number;
  calibration?: { predicted: number; actual: number; n: number }[];
};
