import { useMemo, useRef, useState } from "react";
import type { TranslationKeys } from "../i18n/translations";
import type { NodeId, TorusEdgeStyle, TorusLayoutResponse } from "../types";
import type { DisplayOptionsState } from "./GraphInputPanel";

const EDGE_STYLE_CONFIG: Record<
  TorusEdgeStyle,
  { color: string; dash?: string; labelKey: TranslationKeys }
> = {
  normal: { color: "#333333", labelKey: "legendNormal" },
  horizontal_wrap: {
    color: "#D55E00",
    dash: "6,3",
    labelKey: "legendHWrap",
  },
  positive_wrap: {
    color: "#0072B2",
    dash: "4,2,1.5,2",
    labelKey: "legendPosWrap",
  },
  negative_wrap: {
    color: "#CC79A7",
    dash: "2,2",
    labelKey: "legendNegWrap",
  },
  horizontal_positive_wrap: {
    color: "#009E73",
    dash: "6,2,1.5,2",
    labelKey: "legendHPosWrap",
  },
  horizontal_negative_wrap: {
    color: "#882255",
    dash: "6,2,1.5,2",
    labelKey: "legendHNegWrap",
  },
};

interface TorusCanvasProps {
  data: TorusLayoutResponse | null;
  displayOptions: DisplayOptionsState;
  hoveredNodeId: NodeId | null;
  onHoverNode: (id: NodeId | null) => void;
  t: (key: TranslationKeys) => string;
}

export function TorusCanvas({
  data,
  displayOptions,
  hoveredNodeId,
  onHoverNode,
  t,
}: TorusCanvasProps) {
  const [hoveredEdgeId, setHoveredEdgeId] = useState<string | null>(null);
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const dragRef = useRef<{ x: number; y: number } | null>(null);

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

  const presentStyles = useMemo(() => {
    if (!data) return [];
    const seen = new Set<TorusEdgeStyle>();
    for (const edge of data.edges) {
      for (const seg of edge.segments) {
        seen.add(seg.style);
      }
    }
    return Array.from(seen);
  }, [data]);

  if (!data) {
    return <div className="canvas-empty">—</div>;
  }

  const SCALE = 70;
  const { bounds } = data;
  const frameX = bounds.x_min * SCALE;
  const frameY = -bounds.y_max * SCALE;
  const frameW = bounds.width * SCALE;
  const frameH = bounds.height * SCALE;

  const pad = displayOptions.showTiles ? 0.35 : 0.6;
  const vbX =
    frameX - (displayOptions.showTiles ? frameW * 0.65 : frameW * 0.12) - pad * SCALE;
  const vbY =
    frameY - (displayOptions.showTiles ? frameH * 0.65 : frameH * 0.12) - pad * SCALE;
  const vbW =
    frameW * (displayOptions.showTiles ? 2.3 : 1.24) + pad * 2 * SCALE;
  const vbH =
    frameH * (displayOptions.showTiles ? 2.3 : 1.24) + pad * 2 * SCALE;

  const hasHover = hoveredNodeId !== null || hoveredEdgeId !== null;
  const isEdgeHighlighted = (edgeId: string, source: NodeId, target: NodeId) => {
    if (!hasHover) return true;
    if (hoveredEdgeId !== null) return edgeId === hoveredEdgeId;
    return source === hoveredNodeId || target === hoveredNodeId;
  };

  const tileOffsets = displayOptions.showTiles
    ? [-1, 0, 1].flatMap((dx) => [-1, 0, 1].map((dy) => ({ dx, dy })))
    : [{ dx: 0, dy: 0 }];

  const handleWheel = (e: React.WheelEvent<SVGSVGElement>) => {
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.12 : 0.89;
    setZoom((z) => Math.min(8, Math.max(0.35, z * factor)));
  };

  const handlePointerDown = (e: React.PointerEvent<SVGSVGElement>) => {
    dragRef.current = { x: e.clientX, y: e.clientY };
  };

  const handlePointerMove = (e: React.PointerEvent<SVGSVGElement>) => {
    if (!dragRef.current) return;
    const dx = e.clientX - dragRef.current.x;
    const dy = e.clientY - dragRef.current.y;
    dragRef.current = { x: e.clientX, y: e.clientY };
    setPan((prev) => ({ x: prev.x + dx, y: prev.y + dy }));
  };

  const handlePointerUp = () => {
    dragRef.current = null;
  };

  const resetView = () => {
    setZoom(1);
    setPan({ x: 0, y: 0 });
  };

  const viewCenter = { x: vbX + vbW / 2, y: vbY + vbH / 2 };

  return (
    <div className="canvas-wrapper">
      <div className="canvas-toolbar">
        <button type="button" className="mini-btn" onClick={resetView}>
          {t("resetView")}
        </button>
      </div>
      <svg
        className="layout-svg"
        viewBox={`${vbX} ${vbY} ${vbW} ${vbH}`}
        onWheel={handleWheel}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerLeave={handlePointerUp}
      >
        <defs>
          {(Object.keys(EDGE_STYLE_CONFIG) as TorusEdgeStyle[]).map((styleKey) => (
            <marker
              key={styleKey}
              id={`arrow-${styleKey}`}
              viewBox="0 0 10 10"
              refX="14"
              refY="5"
              markerWidth="6"
              markerHeight="6"
              orient="auto-start-reverse"
            >
              <path d="M 0 1.5 L 8.5 5 L 0 8.5 z" fill={EDGE_STYLE_CONFIG[styleKey].color} />
            </marker>
          ))}
          <marker
            id="arrow-tile-muted"
            viewBox="0 0 10 10"
            refX="14"
            refY="5"
            markerWidth="5"
            markerHeight="5"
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
                  stroke={isCenter ? "#1f2937" : "#cbd5e1"}
                  strokeWidth={isCenter ? 1.8 / zoom : 1 / zoom}
                  strokeDasharray={isCenter ? undefined : "4,4"}
                />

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
                        const styleCfg = EDGE_STYLE_CONFIG[seg.style];
                        const color = isCenter ? styleCfg.color : "#8b95a5";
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
                            strokeDasharray={styleCfg.dash}
                            markerEnd={
                              seg.has_arrow
                                ? `url(#${isCenter ? `arrow-${seg.style}` : "arrow-tile-muted"})`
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
                      key={String(node.id)}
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

      {displayOptions.showLegend && presentStyles.length > 0 && (
        <div className="legend-bar">
          {presentStyles.map((styleKey) => {
            const cfg = EDGE_STYLE_CONFIG[styleKey];
            return (
              <span key={styleKey} className="legend-item">
                <svg width="24" height="10">
                  <line
                    x1="0"
                    y1="5"
                    x2="24"
                    y2="5"
                    stroke={cfg.color}
                    strokeWidth="2.2"
                    strokeDasharray={cfg.dash}
                  />
                </svg>
                <span>{t(cfg.labelKey)}</span>
              </span>
            );
          })}
        </div>
      )}
    </div>
  );
}
