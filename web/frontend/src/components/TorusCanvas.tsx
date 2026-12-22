import { useViewport } from "./useViewport";
import { useId, useMemo, useState } from "react";
import type { TranslationKeys } from "../i18n/translations";
import type { NodeId, PeriodicLayoutResponse } from "../types";
import type { DisplayOptionsState } from "./GraphInputPanel";

const EDGE_COLOR = "#333333";

interface TorusCanvasProps {
  data: PeriodicLayoutResponse | null;
  surface?: "torus" | "cylinder";
  displayOptions: DisplayOptionsState;
  hoveredNodeId: NodeId | null;
  onHoverNode: (id: NodeId | null) => void;
  t: (key: TranslationKeys) => string;
}

export function TorusCanvas({
  data,
  surface = "torus",
  displayOptions,
  hoveredNodeId,
  onHoverNode,
  t,
}: TorusCanvasProps) {
  const markerId = useId();
  const [hoveredEdgeId, setHoveredEdgeId] = useState<string | null>(null);
  const { svgProps, toolbar, zoom, pan } = useViewport(t);

  const relatedNodeIds = useMemo(() => {
    const set = new Set<NodeId>();
    if (!data) return set;
    if (hoveredNodeId !== null) {
      set.add(hoveredNodeId);
      for (const edge of data.edges) {
        if (edge.source === hoveredNodeId || edge.target === hoveredNodeId) {
          set.add(edge.source);
          set.add(edge.target);
        }
      }
    }
    if (hoveredEdgeId !== null) {
      const found = data.edges.find((e) => e.id === hoveredEdgeId);
      if (found) {
        set.add(found.source);
        set.add(found.target);
      }
    }
    return set;
  }, [data, hoveredNodeId, hoveredEdgeId]);

  if (!data) {
    return <div className="canvas-empty">—</div>;
  }

  const SCALE = 70;
  const { bounds } = data;
  const frameX = bounds.x_min * SCALE;
  const frameY = -bounds.y_max * SCALE;
  const frameW = bounds.width * SCALE;
  const frameH = bounds.height * SCALE;

  const showVerticalTiles = displayOptions.showTiles && surface === "torus";
  const pad = displayOptions.showTiles ? 0.35 : 0.6;
  const vbX =
    frameX - (displayOptions.showTiles ? frameW * 0.65 : frameW * 0.12) - pad * SCALE;
  const vbY =
    frameY - (showVerticalTiles ? frameH * 0.65 : frameH * 0.12) - pad * SCALE;
  const vbW =
    frameW * (displayOptions.showTiles ? 2.3 : 1.24) + pad * 2 * SCALE;
  const vbH =
    frameH * (showVerticalTiles ? 2.3 : 1.24) + pad * 2 * SCALE;

  const hasHover = hoveredNodeId !== null || hoveredEdgeId !== null;
  const isEdgeHighlighted = (edgeId: string, source: NodeId, target: NodeId) => {
    if (!hasHover) return true;
    if (hoveredEdgeId !== null) return edgeId === hoveredEdgeId;
    return source === hoveredNodeId || target === hoveredNodeId;
  };

  const tileOffsets = displayOptions.showTiles
    ? [-1, 0, 1].flatMap((dx) => (showVerticalTiles ? [-1, 0, 1] : [0]).map((dy) => ({ dx, dy })))
    : [{ dx: 0, dy: 0 }];

  const viewCenter = { x: vbX + vbW / 2, y: vbY + vbH / 2 };

  return (
    <div className="canvas-wrapper">
      {toolbar}
      <svg
        className="layout-svg"
        viewBox={`${vbX} ${vbY} ${vbW} ${vbH}`}
        {...svgProps}
        role="img"
        aria-label={t(surface === "torus" ? "methodTorus" : "methodCylinder")}
      >
        <defs>
          {/* Paths end at the node center. Offset arrow tips by the node radius,
              independently of the stroke width used for highlighting and zoom. */}
          <marker
            id={`${markerId}-arrow`}
            viewBox="0 0 10 10"
            markerUnits="userSpaceOnUse"
            refX="23"
            refY="5"
            markerWidth="10"
            markerHeight="10"
            orient="auto-start-reverse"
          >
            <path d="M 0 1.5 L 8.5 5 L 0 8.5 z" fill={EDGE_COLOR} />
          </marker>
          <marker
            id={`${markerId}-muted`}
            viewBox="0 0 10 10"
            markerUnits="userSpaceOnUse"
            refX="23"
            refY="5"
            markerWidth="10"
            markerHeight="10"
            orient="auto-start-reverse"
          >
            <path d="M 0 1.5 L 8.5 5 L 0 8.5 z" fill="#999999" />
          </marker>
        </defs>

        <g
          transform={`translate(${pan.x} ${pan.y}) translate(${viewCenter.x} ${viewCenter.y}) scale(${zoom}) translate(${-viewCenter.x} ${-viewCenter.y})`}
        >
          {tileOffsets.map(({ dx, dy }) => {
            const isCenter = dx === 0 && dy === 0;
            const offsetX = dx * frameW;
            const offsetY = -dy * frameH;
            return (
              <g
                key={`${dx},${dy}`}
                transform={`translate(${offsetX} ${offsetY})`}
                opacity={isCenter ? 1 : 0.28}
              >
                <rect
                  x={frameX}
                  y={frameY}
                  width={frameW}
                  height={frameH}
                  fill={isCenter ? "#ffffff" : "#f4f5f7"}
                  stroke={surface === "cylinder" ? "none" : isCenter ? "#1f2937" : "#cbd5e1"}
                  strokeWidth={isCenter ? 1.8 / zoom : 1 / zoom}
                  strokeDasharray={isCenter ? undefined : "4,4"}
                />

                {surface === "cylinder" && [frameX, frameX + frameW].map((x) => (
                  <line key={x} x1={x} x2={x} y1={frameY} y2={frameY + frameH}
                    stroke="#475569" strokeWidth={1.5 / zoom} strokeDasharray="4,4" />
                ))}

                {data.edges.map((edge) => {
                  const highlighted = isEdgeHighlighted(
                    edge.id,
                    edge.source,
                    edge.target,
                  );
                  const edgeOpacity = highlighted ? 1 : 0.16;
                  return (
                    <g
                      key={edge.id}
                      opacity={edgeOpacity}
                      onMouseEnter={() => setHoveredEdgeId(edge.id)}
                      onMouseLeave={() => setHoveredEdgeId(null)}
                      style={{ cursor: "pointer" }}
                    >
                      {edge.segments.map((seg, idx) => {
                        const color = isCenter ? EDGE_COLOR : "#8b95a5";
                        const x1 = seg.source_pos.x * SCALE;
                        const y1 = -seg.source_pos.y * SCALE;
                        const x2 = seg.target_pos.x * SCALE;
                        const y2 = -seg.target_pos.y * SCALE;
                        return (
                          <line
                            key={idx}
                            x1={x1}
                            y1={y1}
                            x2={x2}
                            y2={y2}
                            stroke={color}
                            strokeWidth={(highlighted && hasHover ? 2.6 : 1.7) / Math.sqrt(zoom)}
                            markerEnd={
                              seg.has_arrow
                                ? `url(#${markerId}-${isCenter ? "arrow" : "muted"})`
                                : undefined
                            }
                          />
                        );
                      })}
                    </g>
                  );
                })}

                {data.nodes.map((node) => {
                  if (node.is_dummy && !displayOptions.showDummy) return null;
                  const cx = node.x * SCALE;
                  const cy = -node.y * SCALE;
                  const r = node.is_dummy ? 4.2 : 13;
                  const active =
                    !hasHover || node.is_dummy || relatedNodeIds.has(node.id);
                  return (
                    <g
                      key={JSON.stringify(node.id)}
                      opacity={active ? 1 : 0.25}
                      onMouseEnter={() => !node.is_dummy && onHoverNode(node.id)}
                      onMouseLeave={() => !node.is_dummy && onHoverNode(null)}
                      style={{ cursor: node.is_dummy ? "default" : "pointer" }}
                    >
                      <circle
                        cx={cx}
                        cy={cy}
                        r={r}
                        fill={
                          node.is_dummy
                            ? "#777777"
                            : hoveredNodeId === node.id
                              ? "#fde68a"
                              : isCenter
                                ? "#e8f1fa"
                                : "#e2e8f0"
                        }
                        stroke={
                          node.is_dummy
                            ? "#ffffff"
                            : hoveredNodeId === node.id
                              ? "#d97706"
                              : "#2b5c8f"
                        }
                        strokeWidth={node.is_dummy ? 0.8 : 1.5}
                      />
                      {!node.is_dummy && (
                        <text
                          x={cx}
                          y={cy}
                          textAnchor="middle"
                          dominantBaseline="central"
                          fontSize={10.5}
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
            );
          })}

          {displayOptions.showLayerLabels &&
            Array.from({ length: bounds.layer_count }, (_, idx) => (
              <text
                key={idx}
                x={idx * SCALE}
                y={frameY - 10}
                textAnchor="middle"
                fontSize={11}
                fill="#475569"
                fontWeight={600}
              >
                L{idx}
              </text>
            ))}
        </g>
      </svg>

      {displayOptions.showLegend && data.edges.length > 0 && (
        <div className="legend-bar">
          <span className="legend-item">
            <svg width="24" height="10">
              <line
                x1="0"
                y1="5"
                x2="24"
                y2="5"
                stroke={EDGE_COLOR}
                strokeWidth="2.2"
              />
            </svg>
            <span>{t("legendEdge")}</span>
          </span>
        </div>
      )}
    </div>
  );
}
