import { useCallback, useEffect, useRef, useState } from "react";
import {
  fetchCylinderLayout,
  fetchPresets,
  fetchRadialLayout,
  fetchTorusLayout,
  generateGraphApi,
  type GenerateParams,
} from "./api/client";
import { ComparisonView, type ViewMode } from "./components/ComparisonView";
import {
  GraphInputPanel,
  type DisplayOptionsState,
} from "./components/GraphInputPanel";
import { MetricsTable } from "./components/MetricsTable";
import {
  TRANSLATIONS,
  type Locale,
  type TranslationKeys,
} from "./i18n/translations";
import { computeDotLayout } from "./layouts/graphvizDot";
import { useLayout } from "./components/useLayout";
import type { GraphData, GraphPreset } from "./types";

const FALLBACK_PRESETS: GraphPreset[] = [
  {
    id: "double_cycle_demo",
    title_en: "Double Feedback Cycle (N=6)",
    title_ja: "二重フィードバック閉路 (N=6)",
    description_en:
      "Minimal example showing forward flow with torus wrap-around.",
    description_ja:
      "全辺を左から右に保ったままトーラス境界で折り返す最小例。",
    nodes: [0, 1, 2, 3, 4, 5],
    edges: [
      [0, 1],
      [1, 2],
      [2, 3],
      [3, 0],
      [2, 4],
      [4, 5],
      [5, 1],
    ],
  },
];

export function App() {
  const [locale, setLocale] = useState<Locale>("en");
  const t = useCallback(
    (key: TranslationKeys) => TRANSLATIONS[locale][key],
    [locale],
  );

  const [presets, setPresets] = useState<GraphPreset[]>(FALLBACK_PRESETS);
  const [graph, setGraph] = useState<GraphData>(FALLBACK_PRESETS[0]);
  const [source, setSource] = useState<"presets" | "custom" | "generator">("presets");
  const [generationError, setGenerationError] = useState<string | null>(null);
  const generation = useRef(0);
  const [isGenerating, setIsGenerating] = useState(false);
  const [viewMode, setViewMode] = useState<ViewMode>("parallel");
  const [displayOptions, setDisplayOptions] = useState<DisplayOptionsState>({
    showTiles: true,
    showDummy: true,
    showLayerLabels: true,
    showLegend: true,
  });

  const torusState = useLayout(graph, fetchTorusLayout);
  const cylinderState = useLayout(graph, fetchCylinderLayout);
  const dotState = useLayout(graph, computeDotLayout);
  const radialState = useLayout(graph, fetchRadialLayout);

  useEffect(() => {
    document.documentElement.lang = locale;
    document.title = t("appTitle");
  }, [locale, t]);

  useEffect(() => {
    let active = true;
    fetchPresets()
      .then((list) => {
        if (active && list.length > 0) {
          setPresets(list);
        }
      })
      .catch(() => {
        // Fallback preset remains active if API is unreachable
      });
    return () => {
      active = false;
    };
  }, []);

  const handleSelect = (next: GraphData, kind: typeof source) => {
    generation.current += 1;
    setIsGenerating(false);
    setGenerationError(null);
    setGraph(next);
    setSource(kind);
  };

  const handleGenerate = async (params: GenerateParams) => {
    const request = ++generation.current;
    setIsGenerating(true);
    setGenerationError(null);
    try {
      const generated = await generateGraphApi(params);
      if (request === generation.current) handleSelect(generated, "generator");
    } catch (err) {
      if (request !== generation.current) return;
      setGenerationError(err instanceof Error ? err.message : String(err));
      setIsGenerating(false);
    }
  };

  return (
    <div className="app-shell">
      <header className="top-header">
        <svg className="brand" width="44" height="44" viewBox="0 0 44 44" aria-hidden="true">
          <rect width="44" height="44" rx="11" fill="#115e59" />
          <path d="M0 23H9L22 11L35 23H44M9 23L22 34L35 23" fill="none" stroke="#99f6e4" strokeWidth="2" />
          {[ [9,23], [22,11], [22,34], [35,23] ].map(([x,y]) => (
            <circle key={x + "," + y} cx={x} cy={y} r="3.5" fill="white" />
          ))}
        </svg>
        <div>
          <h1>{t("appTitle")}</h1>
          <p className="subtitle">PacificVis 2027 VisNotes · {t("appSubtitle")}</p>
        </div>
        <button
          type="button"
          className="lang-btn"
          onClick={() => setLocale((l) => (l === "en" ? "ja" : "en"))}
        >
          {locale === "en" ? "日本語" : "English"}
        </button>
      </header>

      <div className="main-grid">
        <GraphInputPanel
          locale={locale}
          t={t}
          presets={presets}
          currentGraph={graph}
          displayOptions={displayOptions}
          onChangeDisplayOptions={setDisplayOptions}
          onGenerate={handleGenerate}
          onSelectGraph={handleSelect}
          generationError={generationError}
          source={source}
          isGenerating={isGenerating}
        />

        <main className="workspace">
          <ComparisonView
            t={t}
            viewMode={viewMode}
            onChangeViewMode={setViewMode}
            torus={torusState}
            cylinder={cylinderState}
            dot={dotState}
            radial={radialState}
            displayOptions={displayOptions}
          />
          <MetricsTable
            t={t}
            torus={torusState.data}
            cylinder={cylinderState.data}
            dot={dotState.data}
            radial={radialState.data}
          />
        </main>
      </div>
    </div>
  );
}
