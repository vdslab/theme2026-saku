import type {
  CylinderLayoutResponse,
  GraphData,
  GraphPreset,
  GraphType,
  RadialLayoutResponse,
  TorusLayoutResponse,
} from "../types";

const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/$/, "") || "";

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: {
      "Content-Type": "application/json",
    },
    ...init,
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = (await res.json()) as { detail?: unknown };
      if (typeof body.detail === "string") {
        detail = body.detail;
      } else if (body.detail) {
        detail = JSON.stringify(body.detail);
      }
    } catch {
      // ignore parse failure
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

export async function fetchPresets(): Promise<GraphPreset[]> {
  const data = await requestJson<{ presets: GraphPreset[] }>("/api/graph/presets");
  return data.presets;
}

export interface GenerateParams {
  graph_type: GraphType;
  n: number;
  seed?: number | null;
  edge_prob: number;
  num_cycles: number;
  cycle_prob: number;
  k: number;
  p: number;
}

export async function generateGraphApi(
  params: GenerateParams,
): Promise<GraphData & { seed: number }> {
  return requestJson<GraphData & { seed: number }>("/api/graph/generate", {
    method: "POST",
    body: JSON.stringify(params),
  });
}

export async function fetchTorusLayout(
  graph: GraphData,
  timeLimitSeconds = 5.0,
): Promise<TorusLayoutResponse> {
  return requestJson<TorusLayoutResponse>("/api/layout/torus", {
    method: "POST",
    body: JSON.stringify({
      nodes: graph.nodes,
      edges: graph.edges,
      time_limit_seconds: timeLimitSeconds,
    }),
  });
}

export async function fetchRadialLayout(
  graph: GraphData,
): Promise<RadialLayoutResponse> {
  return requestJson<RadialLayoutResponse>("/api/layout/radial", {
    method: "POST",
    body: JSON.stringify({
      nodes: graph.nodes,
      edges: graph.edges,
    }),
  });
}

export async function fetchCylinderLayout(
  graph: GraphData,
): Promise<CylinderLayoutResponse> {
  return requestJson<CylinderLayoutResponse>("/api/layout/cylinder", {
    method: "POST",
    body: JSON.stringify({ nodes: graph.nodes, edges: graph.edges }),
  });
}
