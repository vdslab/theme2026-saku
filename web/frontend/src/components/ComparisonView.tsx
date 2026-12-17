import { useState } from "react";
import type { TranslationKeys } from "../i18n/translations";
import type {
  DotLayoutResponse,
  NodeId,
  RadialLayoutResponse,
  TorusLayoutResponse,
} from "../types";
import type { DisplayOptionsState } from "./GraphInputPanel";
import { PlanarCanvas } from "./PlanarCanvas";
import { StatusBadge } from "./StatusBadge";
import { TorusCanvas } from "./TorusCanvas";

export type ViewMode = "parallel" | "torus" | "dot" | "radial";

interface PanelState<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
}

interface ComparisonViewProps {
  t: (key: TranslationKeys) => string;
  viewMode: ViewMode;
  onChangeViewMode: (mode: ViewMode) => void;
  torus: PanelState<TorusLayoutResponse>;
  dot: PanelState<DotLayoutResponse>;
  radial: PanelState<RadialLayoutResponse>;
  displayOptions: DisplayOptionsState;
}

export function ComparisonView({
  t,
  viewMode,
  onChangeViewMode,
  torus,
  dot,
  radial,
  displayOptions,
}: ComparisonViewProps) {
  const [hoveredNodeId, setHoveredNodeId] = useState<NodeId | null>(null);

  const showTorus = viewMode === "parallel" || viewMode === "torus";
  const showDot = viewMode === "parallel" || viewMode === "dot";
  const showRadial = viewMode === "parallel" || viewMode === "radial";

  return (
    <div className="comparison-container">
      <div className="view-mode-bar">
        <button
          type="button"
          className={viewMode === "parallel" ? "mode-btn active" : "mode-btn"}
          onClick={() => onChangeViewMode("parallel")}
        >
          {t("viewParallel")}
        </button>
        <button
          type="button"
          className={viewMode === "torus" ? "mode-btn active" : "mode-btn"}
          onClick={() => onChangeViewMode("torus")}
        >
          {t("viewFocusTorus")}
        </button>
        <button
          type="button"
          className={viewMode === "dot" ? "mode-btn active" : "mode-btn"}
          onClick={() => onChangeViewMode("dot")}
        >
          {t("viewFocusDot")}
        </button>
        <button
          type="button"
          className={viewMode === "radial" ? "mode-btn active" : "mode-btn"}
          onClick={() => onChangeViewMode("radial")}
        >
          {t("viewFocusRadial")}
        </button>
      </div>

      <div className={viewMode === "parallel" ? "canvas-grid" : "canvas-single"}>
        {showTorus && (
          <div className="panel-card canvas-card">
            <div className="canvas-header">
              <span className="canvas-title">{t("methodTorus")}</span>
              {torus.data && <StatusBadge status={torus.data.solver.status} t={t} />}
            </div>
            {torus.loading && <div className="canvas-status">{t("loading")}</div>}
            {torus.error && <div className="error-text">{torus.error}</div>}
            {!torus.loading && !torus.error && (
              <TorusCanvas
                data={torus.data}
                displayOptions={displayOptions}
                hoveredNodeId={hoveredNodeId}
                onHoverNode={setHoveredNodeId}
                t={t}
              />
            )}
          </div>
        )}

        {showDot && (
          <div className="panel-card canvas-card">
            <div className="canvas-header">
              <span className="canvas-title">{t("methodDot")}</span>
            </div>
            {dot.loading && <div className="canvas-status">{t("loading")}</div>}
            {dot.error && <div className="error-text">{dot.error}</div>}
            {!dot.loading && !dot.error && (
              <PlanarCanvas
                mode="dot"
                dotData={dot.data}
                displayOptions={displayOptions}
                hoveredNodeId={hoveredNodeId}
                onHoverNode={setHoveredNodeId}
                t={t}
              />
            )}
          </div>
        )}

        {showRadial && (
          <div className="panel-card canvas-card">
            <div className="canvas-header">
              <span className="canvas-title">{t("methodRadial")}</span>
            </div>
            {radial.loading && <div className="canvas-status">{t("loading")}</div>}
            {radial.error && <div className="error-text">{radial.error}</div>}
            {!radial.loading && !radial.error && (
              <PlanarCanvas
                mode="radial"
                radialData={radial.data}
                displayOptions={displayOptions}
                hoveredNodeId={hoveredNodeId}
                onHoverNode={setHoveredNodeId}
                t={t}
              />
            )}
          </div>
        )}
      </div>
    </div>
  );
}
