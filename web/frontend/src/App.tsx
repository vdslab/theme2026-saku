import { useCallback, useEffect, useState } from "react";
import {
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
import type {
  DotLayoutResponse,
  GraphData,
  GraphPreset,
  RadialLayoutResponse,
  TorusLayoutResponse,
} from "./types";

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
  const [graph, setGraph] = useState<GraphData>({
    nodes: FALLBACK_PRESETS[0].nodes,
    edges: FALLBACK_PRESETS[0].edges,
  });
  const [isGenerating, setIsGenerating] = useState(false);
  const [viewMode, setViewMode] = useState<ViewMode>("parallel");
  const [displayOptions, setDisplayOptions] = useState<DisplayOptionsState>({
    showTiles: true,
    showDummy: true,
    showLayerLabels: true,
    showLegend: true,
  });

  const [torusState, setTorusState] = useState<{
    data: TorusLayoutResponse | null;
    loading: boolean;
    error: string | null;
  }>({ data: null, loading: false, error: null });

  const [dotState, setDotState] = useState<{
    data: DotLayoutResponse | null;
    loading: boolean;
    error: string | null;
  }>({ data: null, loading: false, error: null });

  const [radialState, setRadialState] = useState<{
    data: RadialLayoutResponse | null;
    loading: boolean;
    error: string | null;
  }>({ data: null, loading: false, error: null });

  useEffect(() => {
    let active = true;
    fetchPresets()
      .then((list) => {
        if (active && list.length > 0) {
          setPresets(list);
          setGraph({ nodes: list[0].nodes, edges: list[0].edges });
        }
      })
      .catch(() => {
        // Fallback preset remains active if API is unreachable
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    setTorusState((prev) => ({ ...prev, loading: true, error: null }));
    setDotState((prev) => ({ ...prev, loading: true, error: null }));
    setRadialState((prev) => ({ ...prev, loading: true, error: null }));

    fetchTorusLayout(graph)
      .then((data) => {
        if (!cancelled) setTorusState({ data, loading: false, error: null });
      })
      .catch((err) => {
        if (!cancelled) {
          setTorusState({
            data: null,
            loading: false,
            error: err instanceof Error ? err.message : String(err),
          });
        }
      });

    computeDotLayout(graph)
      .then((data) => {
        if (!cancelled) setDotState({ data, loading: false, error: null });
      })
      .catch((err) => {
        if (!cancelled) {
          setDotState({
            data: null,
            loading: false,
            error: err instanceof Error ? err.message : String(err),
          });
        }
      });

    fetchRadialLayout(graph)
      .then((data) => {
        if (!cancelled) setRadialState({ data, loading: false, error: null });
      })
      .catch((err) => {
        if (!cancelled) {
          setRadialState({
            data: null,
            loading: false,
            error: err instanceof Error ? err.message : String(err),
          });
        }
      });

    return () => {
      cancelled = true;
    };
  }, [graph]);

  const handleGenerate = async (params: GenerateParams) => {
    setIsGenerating(true);
    try {
      const generated = await generateGraphApi(params);
      setGraph({ nodes: generated.nodes, edges: generated.edges });
    } catch (err) {
      setTorusState((prev) => ({
        ...prev,
        error: err instanceof Error ? err.message : String(err),
      }));
    } finally {
      setIsGenerating(false);
    }
  };

  return (
    <div className="app-shell">
      <header className="top-header">
        <div>
          <h1>{t("appTitle")}</h1>
          <p className="subtitle">{t("appSubtitle")}</p>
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
          onSelectGraph={setGraph}
          isGenerating={isGenerating}
        />

        <main className="workspace">
          <ComparisonView
            t={t}
            viewMode={viewMode}
            onChangeViewMode={setViewMode}
            torus={torusState}
            dot={dotState}
            radial={radialState}
            displayOptions={displayOptions}
          />
          <MetricsTable
            t={t}
            torus={torusState.data}
            dot={dotState.data}
            radial={radialState.data}
          />
        </main>
      </div>
    </div>
  );
}
