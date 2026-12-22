import type { TranslationKeys } from "../i18n/translations";
import type {
  CylinderLayoutResponse,
  DotLayoutResponse,
  RadialLayoutResponse,
  TorusLayoutResponse,
} from "../types";
import { StatusBadge } from "./StatusBadge";

interface MetricsTableProps {
  t: (key: TranslationKeys) => string;
  torus: TorusLayoutResponse | null;
  cylinder: CylinderLayoutResponse | null;
  dot: DotLayoutResponse | null;
  radial: RadialLayoutResponse | null;
}

export function MetricsTable({ t, torus, cylinder, dot, radial }: MetricsTableProps) {
  return (
    <section id="metrics" tabIndex={-1} className="panel-card metrics-section">
      <h2>{t("metricsTitle")}</h2>
      <div className="table-scroll">
        <table className="metrics-table">
          <thead>
            <tr>
              <th scope="col">{t("metricName")}</th>
              <th scope="col">{t("viewFocusTorus")}</th>
              <th scope="col">{t("viewFocusCylinder")}</th>
              <th scope="col">{t("viewFocusDot")}</th>
              <th scope="col">{t("viewFocusRadial")}</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <th scope="row">{t("mReverse")}</th>
              <td>
                {torus ? torus.metrics.reverse_direction_edges : "—"}
              </td>
              <td>{cylinder ? cylinder.metrics.reverse_direction_edges : "—"}</td>
              <td>{dot ? dot.metrics.reverse_direction_edges : "—"}</td>
              <td>{radial ? radial.metrics.reverse_direction_edges : "—"}</td>
            </tr>
            <tr>
              <th scope="row">{t("mCrossings")}</th>
              <td>{torus ? torus.metrics.crossings : "—"}</td>
              <td>{cylinder ? cylinder.metrics.crossings : "—"}</td>
              <td>{dot ? dot.metrics.crossings : "—"}</td>
              <td>{radial ? radial.metrics.crossings : "—"}</td>
            </tr>
            <tr>
              <th scope="row">{t("mCombinatorialCrossings")}</th>
              <td>—</td>
              <td>—</td>
              <td>—</td>
              <td>{radial?.metrics.combinatorial_crossings ?? "—"}</td>
            </tr>
            <tr>
              <th scope="row">{t("mBends")}</th>
              <td>{torus ? torus.metrics.bends : "—"}</td>
              <td>{cylinder ? cylinder.metrics.bends : "—"}</td>
              <td>{dot ? dot.metrics.bends : "—"}</td>
              <td>{radial ? radial.metrics.bends : "—"}</td>
            </tr>
            <tr>
              <th scope="row">{t("mHWraps")}</th>
              <td>{torus ? torus.metrics.horizontal_wraps : "—"}</td>
              <td>{cylinder ? cylinder.metrics.horizontal_wraps : "—"}</td>
              <td>{dot ? 0 : "—"}</td>
              <td>{radial ? 0 : "—"}</td>
            </tr>
            <tr>
              <th scope="row">{t("mVWraps")}</th>
              <td>{torus ? torus.metrics.vertical_wraps : "—"}</td>
              <td>{cylinder ? cylinder.metrics.vertical_wraps : "—"}</td>
              <td>{dot ? 0 : "—"}</td>
              <td>—</td>
            </tr>
            <tr>
              <th scope="row">{t("mLayers")}</th>
              <td>{torus ? torus.metrics.layer_count : "—"}</td>
              <td>{cylinder ? cylinder.metrics.layer_count : "—"}</td>
              <td>—</td>
              <td>{radial ? radial.metrics.layer_count : "—"}</td>
            </tr>
            <tr>
              <th scope="row">{t("mDummies")}</th>
              <td>{torus ? torus.metrics.dummy_nodes : "—"}</td>
              <td>{cylinder ? cylinder.metrics.dummy_nodes : "—"}</td>
              <td>—</td>
              <td>{radial ? radial.metrics.dummy_nodes : "—"}</td>
            </tr>
            <tr>
              <th scope="row">{t("mLength")}</th>
              <td>
                {torus ? torus.metrics.total_edge_length.toFixed(2) : "—"}
              </td>
              <td>{cylinder ? cylinder.metrics.total_edge_length.toFixed(2) : "—"}</td>
              <td>{dot ? dot.metrics.total_edge_length.toFixed(2) : "—"}</td>
              <td>
                {radial ? radial.metrics.total_edge_length.toFixed(2) : "—"}
              </td>
            </tr>
            <tr>
              <th scope="row">{t("mTime")}</th>
              <td>{torus ? torus.metrics.layout_seconds.toFixed(3) : "—"}</td>
              <td>{cylinder ? cylinder.metrics.layout_seconds.toFixed(3) : "—"}</td>
              <td>{dot ? dot.metrics.layout_seconds.toFixed(3) : "—"}</td>
              <td>{radial ? radial.metrics.layout_seconds.toFixed(3) : "—"}</td>
            </tr>
            <tr>
              <th scope="row">{t("mStatus")}</th>
              <td>
                {torus ? (
                  <StatusBadge status={torus.solver.status} t={t} />
                ) : (
                  "—"
                )}
              </td>
              <td>{cylinder?.layer_method ?? "—"}</td>
              <td>{dot ? "dot" : "—"}</td>
              <td>{radial ? t("deterministic") : "—"}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  );
}
