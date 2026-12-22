import { useState, type ReactNode } from "react";
import type { TranslationKeys } from "../i18n/translations";
import type {
  CylinderLayoutResponse,
  DotLayoutResponse,
  NodeId,
  RadialLayoutResponse,
  TorusLayoutResponse,
} from "../types";
import type { DisplayOptionsState } from "./GraphInputPanel";
import { PlanarCanvas } from "./PlanarCanvas";
import { StatusBadge } from "./StatusBadge";
import { TorusCanvas } from "./TorusCanvas";
import type { PanelState } from "./useLayout";

export type ViewMode = "parallel" | "torus" | "cylinder" | "dot" | "radial";

interface ComparisonViewProps {
  t: (key: TranslationKeys) => string;
  viewMode: ViewMode;
  onChangeViewMode: (mode: ViewMode) => void;
  torus: PanelState<TorusLayoutResponse>;
  cylinder: PanelState<CylinderLayoutResponse>;
  dot: PanelState<DotLayoutResponse>;
  radial: PanelState<RadialLayoutResponse>;
  displayOptions: DisplayOptionsState;
}

const modes = [
  ["parallel", "viewParallel"],
  ["torus", "viewFocusTorus"],
  ["cylinder", "viewFocusCylinder"],
  ["dot", "viewFocusDot"],
  ["radial", "viewFocusRadial"],
] as const;

export function ComparisonView({
  t,
  viewMode,
  onChangeViewMode,
  torus,
  cylinder,
  dot,
  radial,
  displayOptions,
}: ComparisonViewProps) {
  const [hoveredNodeId, setHoveredNodeId] = useState<NodeId | null>(null);
  const shared = { displayOptions, hoveredNodeId, onHoverNode: setHoveredNodeId, t };

  const panel = (
    mode: Exclude<ViewMode, "parallel">,
    title: TranslationKeys,
    state: PanelState<unknown>,
    canvas: ReactNode,
  ) => {
    if (viewMode !== "parallel" && mode !== viewMode) return null;
    return (
      <section key={mode} className={"panel-card canvas-card " + mode} aria-label={t(title)}>
        <div className="canvas-header">
          <h2>{t(title)}</h2>
          {mode === "torus" && torus.data && (
            <StatusBadge status={torus.data.solver.status} t={t} />
          )}
        </div>
        {state.loading ? (
          <div className="canvas-status" role="status">{t("loading")}</div>
        ) : state.error !== null ? (
          <div className="canvas-status">
            <div className="error-text" role="alert">{t("layoutError")} {state.error}</div>
            <button type="button" className="secondary-btn" onClick={state.retry}>{t("retry")}</button>
          </div>
        ) : canvas}
      </section>
    );
  };

  return (
    <div className="comparison-container">
      <div className="view-mode-bar">
        <div className="mode-group" role="group" aria-label={t("viewMode")}>
          {modes.map(([mode, key]) => (
            <button
              key={mode}
              type="button"
              className="mode-btn"
              aria-pressed={viewMode === mode}
              onClick={() => { setHoveredNodeId(null); onChangeViewMode(mode); }}
            >
              {t(key)}
            </button>
          ))}
        </div>
        <a href="#metrics">{t("metricsTitle")} ↓</a>
      </div>
      <div className={viewMode === "parallel" ? "canvas-grid" : "canvas-single"}>
        {panel("torus", "methodTorus", torus, <TorusCanvas data={torus.data} {...shared} />)}
        {panel("cylinder", "methodCylinder", cylinder, <TorusCanvas surface="cylinder" data={cylinder.data} {...shared} />)}
        {panel("dot", "methodDot", dot, <PlanarCanvas mode="dot" dotData={dot.data} {...shared} />)}
        {panel("radial", "methodRadial", radial, <PlanarCanvas mode="radial" radialData={radial.data} {...shared} />)}
      </div>
    </div>
  );
}
