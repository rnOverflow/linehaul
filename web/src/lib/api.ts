import type { Disruption, ModelInfo, NetworkData, RouteResponse, ShipmentRow, ShipmentView } from "./types";

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...init });
  } catch {
    throw new ApiError(0, "Can't reach the Linehaul server. Check that it is running on port 8000.");
  }
  if (!res.ok) {
    let detail = `Request failed (${res.status}).`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") detail = body.detail;
      else if (Array.isArray(body.detail)) detail = body.detail.map((d: any) => `${(d.loc || []).slice(1).join(".")}: ${d.msg}`).join("; ");
    } catch { /* keep default */ }
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

const post = <T,>(p: string, body?: unknown) => call<T>(p, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

export const api = {
  network: () => call<NetworkData>("/api/network"),
  route: (b: { origin: string; dest: string; weight_kg: number; deadline_h?: number }) => post<RouteResponse>("/api/route", b),
  scenario: (id: string) => post<Disruption[]>(`/api/scenarios/${id}`),
  clearDisruption: (id: number) => call<{ cleared: number }>(`/api/disruptions/${id}`, { method: "DELETE" }),
  control: (b: { speed?: number; paused?: boolean }) => post<{ speed: number; paused: boolean }>("/api/sim/control", b),
  reset: (b: { seed?: number; demand_per_h?: number; chaos_per_day?: number }) => post("/api/sim/reset", b),
  createShipment: (b: { origin: string; dest: string; service: string; weight_kg: number }) => post<ShipmentView>("/api/shipments", b),
  shipment: (id: string) => call<ShipmentView>(`/api/shipments/${encodeURIComponent(id)}`),
  shipments: (filter: string, limit = 8) => call<ShipmentRow[]>(`/api/shipments?filter=${filter}&limit=${limit}`),
  model: () => call<ModelInfo>("/api/model"),
};
