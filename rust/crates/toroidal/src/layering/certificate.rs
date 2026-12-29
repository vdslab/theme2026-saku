//! Solver execution traces and optimality certificates for two-step toroidal layering.
//!
//! Mirrors `experiments/layering_certificates.py`.

use gurobi_rs::prelude::*;
use serde::{Deserialize, Serialize};

use crate::solver::{NormalizedStatus, SolverError, has_assignment, normalize_gurobi_status};

const GRB_OPTIMAL: i32 = 2;
const GRB_INFEASIBLE: i32 = 3;
const GRB_CUTOFF: i32 = 6;

/// Trace entry recorded after optimizing a single Gurobi model.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct SolverTraceEntry {
    /// Model name (e.g., `"Torus_MinFAS_LazyCut"`, `"Torus_Minimize_Torus_Edges"`, `"Torus_Balance_Diff"`).
    pub model: String,
    /// Raw Gurobi status code.
    pub status: i32,
    /// Solver-independent normalized status.
    pub normalized: NormalizedStatus,
    /// Number of incumbent solutions found.
    pub sol_count: i32,
    /// Best objective value if a solution exists.
    pub objective: Option<f64>,
    /// Best dual bound if finite and reported by Gurobi.
    pub bound: Option<f64>,
    /// Solver runtime in seconds reported by Gurobi.
    pub runtime: f64,
}

/// Optimality certificate summary for the three layering decisions.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub struct LayeringCertificate {
    /// Whether minimum wrap count `T*` (`f(n)`) is certified optimal.
    pub first_ok: bool,
    /// Whether every layer-count binary-search probe is certified.
    pub search_all_ok: bool,
    /// Whether the final Step 2 span-balance solve is certified optimal.
    pub step2_ok: bool,
}

/// Inspect a solved Gurobi model and append a [`SolverTraceEntry`] to `trace`.
///
/// # Errors
///
/// Returns [`SolverError::Gurobi`] if querying `status`, `SolCount`, or `Runtime` fails.
pub fn record_model_trace(
    model_name: &str,
    model: &Model,
    trace: &mut Vec<SolverTraceEntry>,
) -> Result<(Status, i32, NormalizedStatus, f64), SolverError> {
    let status = model.status()?;
    let sol_count = model.get_attr(attr::SolCount)?;
    let runtime = model.get_attr(attr::Runtime)?;
    let solved = has_assignment(status, sol_count);
    let normalized = normalize_gurobi_status(status, solved);

    let objective = if sol_count > 0 {
        model.get_attr(attr::ObjVal).ok().filter(|v| v.is_finite())
    } else {
        None
    };
    let bound = model
        .get_attr(attr::ObjBound)
        .ok()
        .filter(|v| v.is_finite() && v.abs() < 1e90);

    trace.push(SolverTraceEntry {
        model: model_name.to_string(),
        status: status as i32,
        normalized,
        sol_count,
        objective,
        bound,
        runtime,
    });

    Ok((status, sol_count, normalized, runtime))
}

fn is_optimal_fas_call(entry: &SolverTraceEntry) -> bool {
    entry.status == GRB_OPTIMAL
        || (entry.sol_count > 0
            && entry
                .objective
                .zip(entry.bound)
                .is_some_and(|(obj, bnd)| bnd > obj.round() - 1.0 + 1e-6))
}

fn is_certified_probe(entry: &SolverTraceEntry, torus_count: usize) -> bool {
    let cap = torus_count as f64;
    matches!(entry.status, GRB_OPTIMAL | GRB_INFEASIBLE | GRB_CUTOFF)
        || (entry.sol_count > 0 && entry.objective.is_some_and(|obj| obj.round() <= cap))
        || entry.bound.is_some_and(|bnd| bnd > cap + 1e-6)
}

/// Evaluate optimality certificates from the recorded solver trace.
#[must_use]
pub fn check_layering_certificates(
    trace: &[SolverTraceEntry],
    layer_count: Option<usize>,
    torus_count: Option<usize>,
) -> LayeringCertificate {
    let (Some(_), Some(tc)) = (layer_count, torus_count) else {
        return LayeringCertificate {
            first_ok: false,
            search_all_ok: false,
            step2_ok: false,
        };
    };

    let fas_calls: Vec<&SolverTraceEntry> = trace
        .iter()
        .filter(|e| e.model == "Torus_MinFAS_LazyCut")
        .collect();
    let search_calls: Vec<&SolverTraceEntry> = trace
        .iter()
        .filter(|e| e.model == "Torus_Minimize_Torus_Edges")
        .collect();
    let balance_calls: Vec<&SolverTraceEntry> = trace
        .iter()
        .filter(|e| e.model == "Torus_Balance_Diff")
        .collect();

    let (first_ok, search_all_ok) = if !fas_calls.is_empty() {
        let sum_obj: i64 = fas_calls
            .iter()
            .filter_map(|c| c.objective.map(|o| o.round() as i64))
            .sum();
        let f_ok = fas_calls.iter().all(|c| is_optimal_fas_call(c)) && sum_obj == tc as i64;
        let s_ok = f_ok && search_calls.iter().all(|c| is_certified_probe(c, tc));
        (f_ok, s_ok)
    } else if tc == 0 {
        (true, search_calls.iter().all(|c| is_certified_probe(c, tc)))
    } else if let Some((first, rest)) = search_calls.split_first() {
        let f_ok = first.status == GRB_OPTIMAL
            || (first
                .objective
                .is_some_and(|o| (o - tc as f64).abs() < 1e-6)
                && first.bound.is_some_and(|b| b > tc as f64 - 1.0 + 1e-6));
        let s_ok = f_ok && rest.iter().all(|c| is_certified_probe(c, tc));
        (f_ok, s_ok)
    } else {
        (false, false)
    };

    let step2_ok = balance_calls.last().is_some_and(|last| {
        last.status == GRB_OPTIMAL
            || last
                .objective
                .zip(last.bound)
                .is_some_and(|(obj, bnd)| bnd > obj.round() - 1.0 + 1e-6)
    });

    LayeringCertificate {
        first_ok,
        search_all_ok,
        step2_ok,
    }
}
