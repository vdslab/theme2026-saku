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
  onSelectGraph: (graph: GraphData, source: "presets" | "custom") => void;
  source: "presets" | "custom" | "generator";
  generationError: string | null;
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
  source,
  generationError,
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

  const preset = "id" in currentGraph
    ? presets.find((item) => item.id === currentGraph.id)
    : undefined;
  const title = (item: GraphPreset) => locale === "ja" ? item.title_ja : item.title_en;
  const currentName = preset ? title(preset) : t(source === "custom" ? "tabCustom" : "tabGenerator");
  const maxK = Math.min(12, 2 * Math.floor((n - 1) / 2));
  const handleGenerate = () => {
    onGenerate({
      graph_type: graphType,
      n,
      seed,
      edge_prob: edgeProb,
      num_cycles: numCycles,
      cycle_prob: cycleProb,
      k: Math.min(k, maxK),
      p,
    });
  };

  const handleApplyCustom = () => {
    try {
      const parsed = parseCustomGraph(customText);
      setCustomError(null);
      onSelectGraph(parsed, "custom");
    } catch (err) {
      setCustomError(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <aside className="sidebar panel-card" aria-label={t("currentGraph")}>
      <div className="input-panel">
        <div className="tab-row">
          <button
            type="button"
            className="tab-btn"
            aria-pressed={tab === "presets"}
            onClick={() => setTab("presets")}
          >
            {t("tabPresets")}
          </button>
          <button
            type="button"
            className="tab-btn"
            aria-pressed={tab === "generator"}
            onClick={() => setTab("generator")}
          >
            {t("tabGenerator")}
          </button>
          <button
            type="button"
            className="tab-btn"
            aria-pressed={tab === "custom"}
            onClick={() => setTab("custom")}
          >
            {t("tabCustom")}
          </button>
        </div>

        {tab === "presets" && (
          <div className="preset-picker">
            <select
              aria-label={t("tabPresets")}
              value={preset?.id ?? ""}
              onChange={(event) => {
                const next = presets.find((item) => item.id === event.target.value);
                if (next) onSelectGraph(next, "presets");
              }}
            >
              {!preset && <option value="" disabled>{t("choosePreset")}</option>}
              {presets.map((item) => (
                <option key={item.id} value={item.id}>{title(item)}</option>
              ))}
            </select>
            {preset && (
              <p>{locale === "ja" ? preset.description_ja : preset.description_en}</p>
            )}
          </div>
        )}

        {tab === "generator" && (
          <div className="form-stack">
            <label className="field">
              <span>{t("graphType")}</span>
              <select
                value={graphType}
                onChange={(e) => {
                  const next = e.target.value as GraphType;
                  setGraphType(next);
                  if (next === "watts_strogatz") setN(Math.max(n, 5));
                }}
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
                  aria-label={t("seedLabel")}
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
                    {t("neighborsK")}: <strong>{Math.min(k, maxK)}</strong>
                  </span>
                  <input
                    type="range"
                    min={2}
                    max={maxK}
                    step={2}
                    value={Math.min(k, maxK)}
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
              {t(isGenerating ? "generating" : "generateRun")}
            </button>
            {generationError && (
              <div role="alert" className="error-text">{t("generateError")} {generationError}</div>
            )}
          </div>
        )}

        {tab === "custom" && (
          <div className="form-stack">
            <label htmlFor="graph-text">{t("customPlaceholder")}</label>
            <textarea
              id="graph-text"
              aria-invalid={Boolean(customError)}
              className="custom-textarea"
              rows={5}
              value={customText}
              onChange={(e) => { setCustomText(e.target.value); setCustomError(null); }}
              placeholder={t("customPlaceholder")}
            />
            {customError && <div role="alert" className="error-text">{t("customError")} {customError}</div>}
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

      <fieldset className="display-options">
        <legend>{t("displayOptions")}</legend>
        {(["showTiles", "showDummy", "showLayerLabels", "showLegend"] as const).map((key) => (
          <label key={key}>
            <input
              type="checkbox"
              checked={displayOptions[key]}
              onChange={(event) =>
                onChangeDisplayOptions({ ...displayOptions, [key]: event.target.checked })
              }
            />
            {t(key)}
          </label>
        ))}
      </fieldset>

      <div className="input-footer">
        <div className="summary-stats" role="status">
          <span>
            {t("currentGraph")}{(!preset || tab !== "presets") && <>: <strong>{currentName}</strong></>}
          </span>
          <span>{currentGraph.nodes.length} {t("nodesLabel")} · {currentGraph.edges.length} {t("edgesLabel")}</span>
        </div>
        <p className="interaction-hint">{t("interactionHint")}</p>
      </div>
    </aside>
  );
}
