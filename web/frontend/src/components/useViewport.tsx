import { useEffect, useRef, useState, type PointerEvent } from "react";
import type { TranslationKeys } from "../i18n/translations";

export function useViewport(t: (key: TranslationKeys) => string) {
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const svg = useRef<SVGSVGElement>(null);
  const drag = useRef<{ id: number; x: number; y: number } | null>(null);

  const zoomBy = (factor: number) =>
    setZoom((value) => Math.min(8, Math.max(0.35, value * factor)));

  useEffect(() => {
    const element = svg.current;
    if (!element) return;
    // Do not hijack page scrolling or the browser's own zoom shortcut.
    const wheel = (event: WheelEvent) => {
      if (!event.shiftKey || event.ctrlKey || event.metaKey) return;
      event.preventDefault();
      zoomBy((event.deltaY || event.deltaX) < 0 ? 1.12 : 1 / 1.12);
    };
    element.addEventListener("wheel", wheel, { passive: false });
    return () => element.removeEventListener("wheel", wheel);
  }, []);

  const svgProps = {
    ref: svg,
    style: { touchAction: zoom > 1 ? "none" : "pan-y pinch-zoom" },
    onPointerDown(event: PointerEvent<SVGSVGElement>) {
      if (!event.isPrimary || event.button !== 0) return;
      event.currentTarget.setPointerCapture(event.pointerId);
      drag.current = { id: event.pointerId, x: event.clientX, y: event.clientY };
    },
    onPointerMove(event: PointerEvent<SVGSVGElement>) {
      const previous = drag.current;
      if (previous?.id !== event.pointerId) return;
      const screenScale = event.currentTarget.getScreenCTM()?.a;
      if (!screenScale) return;
      const dx = (event.clientX - previous.x) / screenScale;
      const dy = (event.clientY - previous.y) / screenScale;
      drag.current = { ...previous, x: event.clientX, y: event.clientY };
      setPan(({ x, y }) => ({ x: x + dx, y: y + dy }));
    },
    onLostPointerCapture() { drag.current = null; },
  };

  const toolbar = (
    <div className="canvas-toolbar" title={t("zoomHint")}>
      <button type="button" aria-label={t("zoomOut")} disabled={zoom <= 0.35} onClick={() => zoomBy(0.8)}>−</button>
      <button type="button" aria-label={t("resetView")} title={t("resetView")} onClick={() => {
        setZoom(1);
        setPan({ x: 0, y: 0 });
      }}>
        <span aria-hidden="true">↺ </span>{Math.round(zoom * 100)}%
      </button>
      <button type="button" aria-label={t("zoomIn")} disabled={zoom >= 8} onClick={() => zoomBy(1.25)}>+</button>
    </div>
  );

  return { svgProps, toolbar, zoom, pan };
}
