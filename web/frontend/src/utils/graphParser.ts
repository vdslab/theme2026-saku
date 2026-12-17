import type { EdgePair, GraphData, NodeId } from "../types";

export const MAX_NODES = 50;
export const MAX_EDGES = 200;

function normalizeNodeId(raw: unknown): NodeId {
  if (typeof raw === "number" && Number.isInteger(raw)) {
    return raw;
  }
  const text = String(raw).trim();
  if (/^-?\d+$/.test(text)) {
    return Number(text);
  }
  return text;
}

export function parseCustomGraph(text: string): GraphData {
  const trimmed = text.trim();
  if (!trimmed) {
    throw new Error("Input is empty");
  }

  let nodes: NodeId[] = [];
  let edges: EdgePair[] = [];

  if (trimmed.startsWith("{")) {
    const parsed = JSON.parse(trimmed) as {
      nodes?: unknown[];
      edges?: unknown[][];
    };
    if (!Array.isArray(parsed.nodes) || !Array.isArray(parsed.edges)) {
      throw new Error('JSON must have "nodes" and "edges" arrays');
    }
    nodes = parsed.nodes.map(normalizeNodeId);
    edges = parsed.edges.map((pair) => {
      if (!Array.isArray(pair) || pair.length !== 2) {
        throw new Error("Each edge in JSON must be a 2-element array [u, v]");
      }
      return [normalizeNodeId(pair[0]), normalizeNodeId(pair[1])];
    });
  } else {
    const nodeSet = new Set<NodeId>();
    const lines = trimmed.split(/\r?\n/);
    for (const rawLine of lines) {
      const line = rawLine.trim();
      if (!line || line.startsWith("#") || line.startsWith("//")) continue;
      const parts = line
        .replace(/->/g, " ")
        .replace(/,/g, " ")
        .trim()
        .split(/\s+/);
      if (parts.length === 1) {
        const u = normalizeNodeId(parts[0]);
        if (!nodeSet.has(u)) {
          nodeSet.add(u);
          nodes.push(u);
        }
        continue;
      }
      if (parts.length !== 2) {
        throw new Error(`Invalid edge line: "${line}"`);
      }
      const u = normalizeNodeId(parts[0]);
      const v = normalizeNodeId(parts[1]);
      if (!nodeSet.has(u)) {
        nodeSet.add(u);
        nodes.push(u);
      }
      if (!nodeSet.has(v)) {
        nodeSet.add(v);
        nodes.push(v);
      }
      edges.push([u, v]);
    }
  }

  if (nodes.length === 0) {
    throw new Error("Graph must contain at least 1 node");
  }
  if (nodes.length > MAX_NODES) {
    throw new Error(`Too many nodes (${nodes.length} > ${MAX_NODES})`);
  }
  if (edges.length > MAX_EDGES) {
    throw new Error(`Too many edges (${edges.length} > ${MAX_EDGES})`);
  }
  if (new Set(nodes).size !== nodes.length) {
    throw new Error("Duplicate node IDs detected");
  }
  const nodeLookup = new Set(nodes);
  for (const [u, v] of edges) {
    if (!nodeLookup.has(u) || !nodeLookup.has(v)) {
      throw new Error(`Edge (${u}, ${v}) references unknown node`);
    }
    if (u === v) {
      throw new Error(`Self-loop (${u}, ${v}) is not supported`);
    }
  }
  return { nodes, edges };
}
