import type { SolverStatus } from "../types";
import type { TranslationKeys } from "../i18n/translations";

interface StatusBadgeProps {
  status: SolverStatus;
  t: (key: TranslationKeys) => string;
}

export function StatusBadge({ status, t }: StatusBadgeProps) {
  const labelMap: Record<SolverStatus, TranslationKeys> = {
    OPTIMAL: "statusOptimal",
    FEASIBLE: "statusFeasible",
    INFEASIBLE: "statusInfeasible",
    UNKNOWN: "statusUnknown",
  };
  return (
    <span className={`status-badge status-${status.toLowerCase()}`}>
      {t(labelMap[status])}
    </span>
  );
}
