import { instance } from "@viz-js/viz";
import type { DotLayoutResponse, GraphData, NodeId, Point2D } from "../types";

interface VizDrawOp {
  op?: string;
  points?: number[][];
}

interface VizObject {
  _gvid: number;
  name: string;
  pos?: string;
}

interface VizEdge {
  tail: number;
  head: number;
  _draw_?: VizDrawOp[];
}

interface VizJsonOutput {
  objects?: VizObject[];
  edges?: VizEdge[];
}

const EPS = 1e-6;

let vizPromise: ReturnType<typeof instance> | null = null;

function getViz() {
  if (!vizPromise) {
    vizPromise = instance();
  }
  return vizPromise;
}

function escapeDotId(id: string): string {
  return `"${id.replace(/\\/g, "\\\\").replace(/"/g, '\\"')}"`;
}

function countTurns(corners: Point2D[]): number {
  let count = 0;
  for (let i = 0; i + 2 < corners.length; i += 1) {
    const a = corners[i];
    const b = corners[i + 1];
    const c = corners[i + 2];
    const lx = b.x - a.x;
    const ly = b.y - a.y;
    const rx = c.x - b.x;
    const ry = c.y - b.y;
    if (Math.hypot(lx, ly) <= EPS || Math.hypot(rx, ry) <= EPS) continue;
    const cross = Math.abs(lx * ry - ly * rx);
    const dot = lx * rx + ly * ry;
    const angle = Math.atan2(cross, dot);
    if (angle > Math.PI / 180) {
      count += 1;
    }
  }
  return count;
}

function segmentsCross(
  a: Point2D,
  b: Point2D,
  c: Point2D,
  d: Point2D,
): boolean {
  const rx = b.x - a.x;
  const ry = b.y - a.y;
  const sx = d.x - c.x;
  const sy = d.y - c.y;
  const denom = rx * sy - ry * sx;
  if (Math.abs(denom) <= EPS * Math.hypot(rx, ry) * Math.hypot(sx, sy)) {
    return false;
  }
  const ox = c.x - a.x;
  const oy = c.y - a.y;
  const t = (ox * sy - oy * sx) / denom;
  const u = (ox * ry - oy * rx) / denom;
  const margin = 1e-4;
  return t > margin && t < 1 - margin && u > margin && u < 1 - margin;
}

function countGeometricCrossings(
  edges: Array<{ source: NodeId; target: NodeId; points: Point2D[] }>,
): number {
  let crossings = 0;
  for (let i = 0; i < edges.length; i += 1) {
    for (let j = i + 1; j < edges.length; j += 1) {
      const e1 = edges[i];
      const e2 = edges[j];
      for (let p = 0; p + 1 < e1.points.length; p += 1) {
        const a = e1.points[p];
        const b = e1.points[p + 1];
        if (Math.hypot(b.x - a.x, b.y - a.y) <= EPS) continue;
        for (let q = 0; q + 1 < e2.points.length; q += 1) {
          const c = e2.points[q];
          const d = e2.points[q + 1];
          if (Math.hypot(d.x - c.x, d.y - c.y) <= EPS) continue;
          if (segmentsCross(a, b, c, d)) {
            crossings += 1;
          }
        }
      }
    }
  }
  return crossings;
}

export async function computeDotLayout(
  graph: GraphData,
): Promise<DotLayoutResponse> {
  const started = performance.now();
  const viz = await getViz();
  const idMap = new Map<NodeId, string>();
  const labelMap = new Map<string, NodeId>();

  graph.nodes.forEach((node, idx) => {
    const dotId = `n${idx}`;
    idMap.set(node, dotId);
    labelMap.set(dotId, node);
  });

  const lines: string[] = [
    "digraph {",
    "  rankdir=LR;",
    "  splines=polyline;",
  ];
  for (const node of graph.nodes) {
    lines.push(`  ${escapeDotId(idMap.get(node)!)};`);
  }
  for (const [u, v] of graph.edges) {
    lines.push(`  ${escapeDotId(idMap.get(u)!)} -> ${escapeDotId(idMap.get(v)!)};`);
  }
  lines.push("}");

  const parsed = viz.renderJSON(lines.join("\n"), {
    engine: "dot",
  }) as VizJsonOutput;

  const elapsed = (performance.now() - started) / 1000;
  const gvidToNode = new Map<number, { id: NodeId; pos: Point2D }>();

  for (const obj of parsed.objects ?? []) {
    const originalId = labelMap.get(obj.name);
    if (originalId === undefined || !obj.pos) continue;
    const [px, py] = obj.pos.split(",").map(Number);
    // Invert Y so SVG top-down coordinates match standard Cartesian orientation
    gvidToNode.set(obj._gvid, { id: originalId, pos: { x: px, y: -py } });
  }

  const nodeItems = graph.nodes.map((node) => {
    const found = Array.from(gvidToNode.values()).find((v) => v.id === node);
    return {
      id: node,
      label: String(node),
      x: found?.pos.x ?? 0,
      y: found?.pos.y ?? 0,
    };
  });

  let reverseEdges = 0;
  let sameRankEdges = 0;
  let totalBends = 0;
  let totalLength = 0;

  const edgeItems = (parsed.edges ?? []).map((edge, idx) => {
    const tail = gvidToNode.get(edge.tail);
    const head = gvidToNode.get(edge.head);
    const start = tail?.pos ?? { x: 0, y: 0 };
    const end = head?.pos ?? { x: 0, y: 0 };
    const isReversed = end.x < start.x - EPS;
    if (isReversed) reverseEdges += 1;
    if (Math.abs(end.x - start.x) <= EPS) sameRankEdges += 1;

    const points: Point2D[] = [start];
    const corners: Point2D[] = [start];

    const commands = (edge._draw_ ?? []).filter(
      (op) => op.op === "b" || op.op === "B" || op.op === "L",
    );
    for (const cmd of commands) {
      const control = (cmd.points ?? []).map(([x, y]) => ({ x, y: -y }));
      if (cmd.op === "L") {
        points.push(...control);
        corners.push(...control);
        continue;
      }
      if (control.length >= 1) {
        points.push(control[0]);
        for (let k = 0; k < control.length; k += 3) {
          corners.push(control[k]);
        }
        for (let i = 0; i + 3 < control.length; i += 3) {
          const [a, b, c, d] = control.slice(i, i + 4);
          for (let step = 1; step <= 16; step += 1) {
            const t = step / 16;
            const s = 1 - t;
            points.push({
              x:
                s ** 3 * a.x +
                3 * s * s * t * b.x +
                3 * s * t * t * c.x +
                t ** 3 * d.x,
              y:
                s ** 3 * a.y +
                3 * s * s * t * b.y +
                3 * s * t * t * c.y +
                t ** 3 * d.y,
            });
          }
        }
      }
    }
    points.push(end);
    corners.push(end);

    totalBends += countTurns(corners);
    for (let i = 0; i + 1 < points.length; i += 1) {
      totalLength += Math.hypot(
        points[i + 1].x - points[i].x,
        points[i + 1].y - points[i].y,
      );
    }

    return {
      id: `d${idx}`,
      source: tail?.id ?? idx,
      target: head?.id ?? idx,
      points,
      is_reversed: isReversed,
    };
  });

  const crossings = countGeometricCrossings(edgeItems);
  const allPoints = [
    ...nodeItems.map((n) => ({ x: n.x, y: n.y })),
    ...edgeItems.flatMap((e) => e.points),
  ];
  const xs = allPoints.map((p) => p.x);
  const ys = allPoints.map((p) => p.y);

  return {
    bounds: {
      x_min: xs.length ? Math.min(...xs) : -1,
      x_max: xs.length ? Math.max(...xs) : 1,
      y_min: ys.length ? Math.min(...ys) : -1,
      y_max: ys.length ? Math.max(...ys) : 1,
    },
    nodes: nodeItems,
    edges: edgeItems,
    metrics: {
      crossings,
      bends: totalBends,
      reverse_direction_edges: reverseEdges,
      same_rank_edges: sameRankEdges,
      total_edge_length: totalLength,
      layout_seconds: elapsed,
    },
  };
}
