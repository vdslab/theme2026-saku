import type { TranslationKeys } from "../i18n/translations";
import type {
  DotLayoutResponse,
  RadialLayoutResponse,
  TorusLayoutResponse,
} from "../types";
import { StatusBadge } from "./StatusBadge";

interface MetricsTableProps {
  t: (key: TranslationKeys) => string;
  torus: TorusLayoutResponse | null;
  dot: DotLayoutResponse | null;
  radial: RadialLayoutResponse | null;
}

export function MetricsTable({ t, torus, dot, radial }: MetricsTableProps) {
  return (
    <section className="panel-card metrics-section">
      <div className="card-title">{t("metricsTitle")}</div>
      <div className="table-scroll">
        <table className="metrics-table">
          <thead>
            <tr>
              <th>{t("metricName")}</th>
              <th>{t("methodTorus")}</th>
              <th>{t("methodDot")}</th>
              <th>{t("methodRadial")}</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>{t("mReverse")}</td>
              <td className="highlight-zero">
                {torus ? torus.metrics.reverse_direction_edges : "—"}
              </td>
              <td>{dot ? dot.metrics.reverse_direction_edges : "—"}</td>
              <td>{radial ? radial.metrics.reverse_direction_edges : "—"}</td>
            </tr>
            <tr>
              <td>{t("mCrossings")}</td>
              <td>{torus ? torus.metrics.crossings : "—"}</td>
              <td>{dot ? dot.metrics.crossings : "—"}</td>
              <td>{radial ? radial.metrics.crossings : "—"}</td>
            </tr>
            <tr>
              <td>{t("mBends")}</td>
              <td>{torus ? torus.metrics.bends : "—"}</td>
              <td>{dot ? dot.metrics.bends : "—"}</td>
              <td>{radial ? radial.metrics.bends : "—"}</td>
            </tr>
            <tr>
              <td>{t("mHWraps")}</td>
              <td>{torus ? torus.metrics.horizontal_wraps : "—"}</td>
              <td>0</td>
              <td>0</td>
            </tr>
            <tr>
              <td>{t("mVWraps")}</td>
              <td>{torus ? torus.metrics.vertical_wraps : "—"}</td>
              <td>0</td>
              <td>—</td>
            </tr>
            <tr>
              <td>{t("mLayers")}</td>
              <td>{torus ? torus.metrics.layer_count : "—"}</td>
              <td>—</td>
              <td>{radial ? radial.metrics.layer_count : "—"}</td>
            </tr>
            <tr>
              <td>{t("mDummies")}</td>
              <td>{torus ? torus.metrics.dummy_nodes : "—"}</td>
              <td>—</td>
              <td>{radial ? radial.metrics.dummy_nodes : "—"}</td>
            </tr>
            <tr>
              <td>{t("mLength")}</td>
              <td>
                {torus ? torus.metrics.total_edge_length.toFixed(2) : "—"}
              </td>
              <td>{dot ? dot.metrics.total_edge_length.toFixed(2) : "—"}</td>
              <td>
                {radial ? radial.metrics.total_edge_length.toFixed(2) : "—"}
              </td>
            </tr>
            <tr>
              <td>{t("mTime")}</td>
              <td>{torus ? torus.metrics.layout_seconds.toFixed(3) : "—"}</td>
              <td>{dot ? dot.metrics.layout_seconds.toFixed(3) : "—"}</td>
              <td>{radial ? radial.metrics.layout_seconds.toFixed(3) : "—"}</td>
            </tr>
            <tr>
              <td>{t("mStatus")}</td>
              <td>
                {torus ? (
                  <StatusBadge status={torus.solver.status} t={t} />
                ) : (
                  "—"
                )}
              </td>
              <td>Exact (dot)</td>
              <td>Deterministic</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  );
}
