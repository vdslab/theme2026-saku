import { useViewport } from "./useViewport";
import { useMemo } from "react";
import type { TranslationKeys } from "../i18n/translations";
import type {
  DotLayoutResponse,
  NodeId,
  Point2D,
  RadialLayoutResponse,
} from "../types";
import type { DisplayOptionsState } from "./GraphInputPanel";

interface PlanarCanvasProps {
  mode: "dot" | "radial";
  dotData?: DotLayoutResponse | null;
  radialData?: RadialLayoutResponse | null;
  displayOptions: DisplayOptionsState;
  hoveredNodeId: NodeId | null;
  onHoverNode: (id: NodeId | null) => void;
  t: (key: TranslationKeys) => string;
}

function pointsToSvgPath(points: Point2D[]): string {
  if (points.length === 0) return "";
  return points
    .map((pt, idx) => `${idx === 0 ? "M" : "L"} ${pt.x.toFixed(2)} ${pt.y.toFixed(2)}`)
    .join(" ");
}

export function PlanarCanvas({
  mode,
  dotData,
  radialData,
  displayOptions,
  hoveredNodeId,
  onHoverNode,
  t,
}: PlanarCanvasProps) {
  const { svgProps, toolbar, zoom, pan } = useViewport(t);

  const activeData = mode === "dot" ? dotData : radialData;

  const normalized = useMemo(() => {
    if (!activeData) return null;
    if (mode === "dot" && dotData) {
      const w = Math.max(1, dotData.bounds.x_max - dotData.bounds.x_min);
      const h = Math.max(1, dotData.bounds.y_max - dotData.bounds.y_min);
      const scale = 360 / Math.max(w, h, 1);
      return {
        scale,
        nodes: dotData.nodes.map((n) => ({
          id: n.id,
          label: n.label,
          x: n.x * scale,
          y: n.y * scale,
          is_dummy: false,
        })),
        edges: dotData.edges.map((e) => ({
          id: e.id,
          source: e.source,
          target: e.target,
          points: e.points.map((p) => ({ x: p.x * scale, y: p.y * scale })),
          is_reversed: e.is_reversed,
        })),
        radii: [] as number[],
      };
    }
    if (mode === "radial" && radialData) {
      const scale = 55;
      return {
        scale,
        nodes: radialData.nodes.map((n) => ({
          id: n.id,
          label: n.label,
          x: n.x * scale,
          y: -n.y * scale,
          is_dummy: n.is_dummy,
        })),
        edges: radialData.edges.map((e) => ({
          id: e.id,
          source: e.source,
          target: e.target,
          points: e.points.map((p) => ({ x: p.x * scale, y: -p.y * scale })),
          is_reversed: e.is_reversed,
        })),
        radii: Object.values(radialData.radii)
          .filter((r) => r > 0)
          .map((r) => r * scale),
      };
    }
    return null;
  }, [activeData, mode, dotData, radialData]);

  if (!normalized) {
    return <div className="canvas-empty">—</div>;
  }

  const allXs = [
    ...normalized.nodes.map((n) => n.x),
    ...normalized.edges.flatMap((e) => e.points.map((p) => p.x)),
    ...normalized.radii.flatMap((r) => [-r, r]),
  ];
  const allYs = [
    ...normalized.nodes.map((n) => n.y),
    ...normalized.edges.flatMap((e) => e.points.map((p) => p.y)),
    ...normalized.radii.flatMap((r) => [-r, r]),
  ];
  const minX = Math.min(...allXs);
  const maxX = Math.max(...allXs);
  const minY = Math.min(...allYs);
  const maxY = Math.max(...allYs);
  const pad = 34;
  const vbW = Math.max(100, maxX - minX + pad * 2);
  const vbH = Math.max(100, maxY - minY + pad * 2);
  const vbX = (minX + maxX - vbW) / 2;
  const vbY = (minY + maxY - vbH) / 2;
  const viewCenter = { x: vbX + vbW / 2, y: vbY + vbH / 2 };

  return (
    <div className="canvas-wrapper">
      {toolbar}
      <svg
        className="layout-svg"
        viewBox={`${vbX} ${vbY} ${vbW} ${vbH}`}
        {...svgProps}
        role="img"
        aria-label={t(mode === "dot" ? "methodDot" : "methodRadial")}
      >
        <defs>
          {/* Paths end at the node center. Offset arrow tips by the node radius,
              independently of the stroke width used for highlighting and zoom. */}
          <marker
            id={`planar-arrow-${mode}`}
            viewBox="0 0 10 10"
            markerUnits="userSpaceOnUse"
            refX="22"
            refY="5"
            markerWidth="10"
            markerHeight="10"
            orient="auto-start-reverse"
          >
            <path d="M 0 1.5 L 8.5 5 L 0 8.5 z" fill="#333333" />
          </marker>
          <marker
            id={`planar-arrow-rev-${mode}`}
            viewBox="0 0 10 10"
            markerUnits="userSpaceOnUse"
            refX="22"
            refY="5"
            markerWidth="10"
            markerHeight="10"
            orient="auto-start-reverse"
          >
            <path d="M 0 1.5 L 8.5 5 L 0 8.5 z" fill="#dc2626" />
          </marker>
        </defs>

        <g
          transform={`translate(${pan.x} ${pan.y}) translate(${viewCenter.x} ${viewCenter.y}) scale(${zoom}) translate(${-viewCenter.x} ${-viewCenter.y})`}
        >
          {normalized.radii.map((r, idx) => (
            <circle
              key={idx}
              cx={0}
              cy={0}
              r={r}
              fill="none"
              stroke="#e2e8f0"
              strokeDasharray="3,3"
              strokeWidth={1 / Math.sqrt(zoom)}
            />
          ))}

          {normalized.edges.map((edge) => {
            const highlighted =
              hoveredNodeId === null ||
              edge.source === hoveredNodeId ||
              edge.target === hoveredNodeId;
            return (
              <path
                key={edge.id}
                d={pointsToSvgPath(edge.points)}
                fill="none"
                stroke={edge.is_reversed ? "#dc2626" : "#333333"}
                strokeWidth={(highlighted && hoveredNodeId !== null ? 2.4 : 1.5) / Math.sqrt(zoom)}
                strokeDasharray={edge.is_reversed ? "5,3" : undefined}
                opacity={highlighted ? 1 : 0.18}
                markerEnd={`url(#${edge.is_reversed ? `planar-arrow-rev-${mode}` : `planar-arrow-${mode}`})`}
              />
            );
          })}

          {normalized.nodes.map((node) => {
            if (node.is_dummy && !displayOptions.showDummy) return null;
            const r = node.is_dummy ? 3.5 : 12;
            const isHovered = hoveredNodeId === node.id;
            return (
              <g
                key={JSON.stringify(node.id)}
                opacity={hoveredNodeId === null || isHovered || node.is_dummy ? 1 : 0.45}
                onMouseEnter={() => !node.is_dummy && onHoverNode(node.id)}
                onMouseLeave={() => !node.is_dummy && onHoverNode(null)}
                style={{ cursor: node.is_dummy ? "default" : "pointer" }}
              >
                <circle
                  cx={node.x}
                  cy={node.y}
                  r={r}
                  fill={
                    node.is_dummy
                      ? "#777777"
                      : isHovered
                        ? "#fde68a"
                        : "#e8f1fa"
                  }
                  stroke={
                    node.is_dummy
                      ? "#ffffff"
                      : isHovered
                        ? "#d97706"
                        : "#2b5c8f"
                  }
                  strokeWidth={node.is_dummy ? 0.7 : 1.4}
                />
                {!node.is_dummy && (
                  <text
                    x={node.x}
                    y={node.y}
                    textAnchor="middle"
                    dominantBaseline="central"
                    fontSize={10}
                    fontWeight={600}
                    fill="#111827"
                    pointerEvents="none"
                  >
                    {node.label}
                  </text>
                )}
              </g>
            );
          })}
        </g>
      </svg>

      {displayOptions.showLegend && (
        <div className="legend-bar">
          <span className="legend-item">
            <svg width="24" height="10">
              <line x1="0" y1="5" x2="24" y2="5" stroke="#333333" strokeWidth="2" />
            </svg>
            <span>{t("legendNormal")}</span>
          </span>
          <span className="legend-item">
            <svg width="24" height="10">
              <line
                x1="0"
                y1="5"
                x2="24"
                y2="5"
                stroke="#dc2626"
                strokeWidth="2"
                strokeDasharray="5,3"
              />
            </svg>
            <span>{t("legendReversed")}</span>
          </span>
        </div>
      )}
    </div>
  );
}
