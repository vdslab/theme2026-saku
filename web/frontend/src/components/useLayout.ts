import { useEffect, useState } from "react";
import type { GraphData } from "../types";

export interface PanelState<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
  retry: () => void;
}

// A result is only valid for the input and request that produced it. Never
// compare a slow solver's previous metrics against a new layout.
export function useLayout<T>(
  graph: GraphData,
  compute: (input: GraphData) => Promise<T>,
): PanelState<T> {
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<{
    graph: GraphData;
    attempt: number;
    data: T | null;
    error: string | null;
  } | null>(null);

  useEffect(() => {
    let active = true;
    compute(graph)
      .then((data) => {
        if (active) setResult({ graph, attempt, data, error: null });
      })
      .catch((err) => {
        const error = err instanceof Error ? err.message : String(err);
        if (active) setResult({ graph, attempt, data: null, error });
      });
    return () => { active = false; };
  }, [graph, compute, attempt]);

  const current = result?.graph === graph && result.attempt === attempt ? result : null;
  return {
    data: current?.data ?? null,
    loading: current === null,
    error: current?.error ?? null,
    retry: () => setAttempt((n) => n + 1),
  };
}
