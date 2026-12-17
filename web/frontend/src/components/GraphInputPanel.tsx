import { useState } from "react";
import type { Locale, TranslationKeys } from "../i18n/translations";
import type { GraphData, GraphPreset, GraphType } from "../types";
import type { GenerateParams } from "../api/client";
import { parseCustomGraph } from "../utils/graphParser";

export interface DisplayOptionsState {
  showTiles: boolean;
  showDummy: boolean;
  showLayerLabels: boolean;
  showLegend: boolean;
}

interface GraphInputPanelProps {
  locale: Locale;
  t: (key: TranslationKeys) => string;
  presets: GraphPreset[];
  currentGraph: GraphData;
  displayOptions: DisplayOptionsState;
  onChangeDisplayOptions: (next: DisplayOptionsState) => void;
  onGenerate: (params: GenerateParams) => void;
  onSelectGraph: (graph: GraphData) => void;
  isGenerating: boolean;
}

export function GraphInputPanel({
  locale,
  t,
  presets,
  currentGraph,
  displayOptions,
  onChangeDisplayOptions,
  onGenerate,
  onSelectGraph,
  isGenerating,
}: GraphInputPanelProps) {
  const [tab, setTab] = useState<"generator" | "presets" | "custom">("presets");
  const [graphType, setGraphType] = useState<GraphType>("watts_strogatz");
  const [n, setN] = useState(14);
  const [seed, setSeed] = useState<number>(42);
  const [edgeProb, setEdgeProb] = useState(0.2);
  const [numCycles, setNumCycles] = useState(2);
  const [cycleProb, setCycleProb] = useState(0.3);
  const [k, setK] = useState(4);
  const [p, setP] = useState(0.15);

  const [customText, setCustomText] = useState(
    "0 -> 1\n1 -> 2\n2 -> 3\n3 -> 0\n2 -> 4\n4 -> 5\n5 -> 1",
  );
  const [customError, setCustomError] = useState<string | null>(null);

  const handleGenerate = () => {
    const safeK = Math.min(k, Math.max(2, n - 1 - ((n - 1) % 2)));
    onGenerate({
      graph_type: graphType,
      n,
      seed,
      edge_prob: edgeProb,
      num_cycles: numCycles,
      cycle_prob: cycleProb,
      k: safeK % 2 === 0 ? safeK : Math.max(2, safeK - 1),
      p,
    });
  };

  const handleApplyCustom = () => {
    try {
      const parsed = parseCustomGraph(customText);
      setCustomError(null);
      onSelectGraph(parsed);
    } catch (err) {
      setCustomError(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <aside className="sidebar">
      <div className="panel-card">
        <div className="tab-row">
          <button
            type="button"
            className={tab === "presets" ? "tab-btn active" : "tab-btn"}
            onClick={() => setTab("presets")}
          >
            {t("tabPresets")}
          </button>
          <button
            type="button"
            className={tab === "generator" ? "tab-btn active" : "tab-btn"}
            onClick={() => setTab("generator")}
          >
            {t("tabGenerator")}
          </button>
          <button
            type="button"
            className={tab === "custom" ? "tab-btn active" : "tab-btn"}
            onClick={() => setTab("custom")}
          >
            {t("tabCustom")}
          </button>
        </div>

        {tab === "presets" && (
          <div className="preset-list">
            {presets.map((preset) => (
              <button
                key={preset.id}
                type="button"
                className="preset-item"
                onClick={() =>
                  onSelectGraph({ nodes: preset.nodes, edges: preset.edges })
                }
              >
                <div className="preset-title">
                  {locale === "ja" ? preset.title_ja : preset.title_en}
                </div>
                <div className="preset-desc">
                  {locale === "ja" ? preset.description_ja : preset.description_en}
                </div>
              </button>
            ))}
          </div>
        )}

        {tab === "generator" && (
          <div className="form-stack">
            <label className="field">
              <span>{t("graphType")}</span>
              <select
                value={graphType}
                onChange={(e) => setGraphType(e.target.value as GraphType)}
              >
                <option value="watts_strogatz">Watts–Strogatz</option>
                <option value="cyclic">Cyclic</option>
                <option value="mixed">Mixed (DAG + Cycle)</option>
                <option value="dag">DAG</option>
                <option value="random">Random Connected</option>
              </select>
            </label>

            <label className="field">
              <span>
                {t("nodesCount")}: <strong>{n}</strong>
              </span>
              <input
                type="range"
                min={graphType === "watts_strogatz" ? 5 : 3}
                max={50}
                value={n}
                onChange={(e) => setN(Number(e.target.value))}
              />
            </label>

            <div className="field">
              <span>{t("seedLabel")}</span>
              <div className="seed-row">
                <input
                  type="number"
                  value={seed}
                  onChange={(e) => setSeed(Number(e.target.value))}
                />
                <button
                  type="button"
                  className="secondary-btn"
                  onClick={() => setSeed(Math.floor(Math.random() * 10000))}
                >
                  {t("randomSeed")}
                </button>
              </div>
            </div>

            {graphType === "watts_strogatz" ? (
              <>
                <label className="field">
                  <span>
                    {t("neighborsK")}: <strong>{k}</strong>
                  </span>
                  <input
                    type="range"
                    min={2}
                    max={Math.max(2, Math.min(12, n - 1))}
                    step={2}
                    value={k}
                    onChange={(e) => setK(Number(e.target.value))}
                  />
                </label>
                <label className="field">
                  <span>
                    {t("rewireP")}: <strong>{p.toFixed(2)}</strong>
                  </span>
                  <input
                    type="range"
                    min={0}
                    max={1}
                    step={0.05}
                    value={p}
                    onChange={(e) => setP(Number(e.target.value))}
                  />
                </label>
              </>
            ) : (
              <>
                <label className="field">
                  <span>
                    {t("edgeProb")}: <strong>{edgeProb.toFixed(2)}</strong>
                  </span>
                  <input
                    type="range"
                    min={0}
                    max={0.6}
                    step={0.02}
                    value={edgeProb}
                    onChange={(e) => setEdgeProb(Number(e.target.value))}
                  />
                </label>
                {graphType === "cyclic" && (
                  <label className="field">
                    <span>
                      {t("numCycles")}: <strong>{numCycles}</strong>
                    </span>
                    <input
                      type="range"
                      min={1}
                      max={6}
                      value={numCycles}
                      onChange={(e) => setNumCycles(Number(e.target.value))}
                    />
                  </label>
                )}
                {graphType === "mixed" && (
                  <label className="field">
                    <span>
                      {t("cycleProb")}: <strong>{cycleProb.toFixed(2)}</strong>
                    </span>
                    <input
                      type="range"
                      min={0}
                      max={1}
                      step={0.05}
                      value={cycleProb}
                      onChange={(e) => setCycleProb(Number(e.target.value))}
                    />
                  </label>
                )}
              </>
            )}

            <button
              type="button"
              className="primary-btn"
              onClick={handleGenerate}
              disabled={isGenerating}
            >
              {t("generateRun")}
            </button>
          </div>
        )}

        {tab === "custom" && (
          <div className="form-stack">
            <textarea
              className="custom-textarea"
              rows={8}
              value={customText}
              onChange={(e) => setCustomText(e.target.value)}
              placeholder={t("customPlaceholder")}
            />
            {customError && <div className="error-text">{customError}</div>}
            <button
              type="button"
              className="primary-btn"
              onClick={handleApplyCustom}
            >
              {t("runCustom")}
            </button>
          </div>
        )}
      </div>

      <div className="panel-card">
        <div className="card-title">{t("displayOptions")}</div>
        <label className="checkbox-row">
          <input
            type="checkbox"
            checked={displayOptions.showTiles}
            onChange={(e) =>
              onChangeDisplayOptions({
                ...displayOptions,
                showTiles: e.target.checked,
              })
            }
          />
          <span>{t("showTiles")}</span>
        </label>
        <label className="checkbox-row">
          <input
            type="checkbox"
            checked={displayOptions.showDummy}
            onChange={(e) =>
              onChangeDisplayOptions({
                ...displayOptions,
                showDummy: e.target.checked,
              })
            }
          />
          <span>{t("showDummy")}</span>
        </label>
        <label className="checkbox-row">
          <input
            type="checkbox"
            checked={displayOptions.showLayerLabels}
            onChange={(e) =>
              onChangeDisplayOptions({
                ...displayOptions,
                showLayerLabels: e.target.checked,
              })
            }
          />
          <span>{t("showLayerLabels")}</span>
        </label>
        <label className="checkbox-row">
          <input
            type="checkbox"
            checked={displayOptions.showLegend}
            onChange={(e) =>
              onChangeDisplayOptions({
                ...displayOptions,
                showLegend: e.target.checked,
              })
            }
          />
          <span>{t("showLegend")}</span>
        </label>
      </div>

      <div className="panel-card summary-card">
        <div className="card-title">{t("currentGraph")}</div>
        <div className="summary-stats">
          <span>
            <strong>{currentGraph.nodes.length}</strong> {t("nodesLabel")}
          </span>
          <span>
            <strong>{currentGraph.edges.length}</strong> {t("edgesLabel")}
          </span>
        </div>
      </div>
    </aside>
  );
}
